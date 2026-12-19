"""Opt-in, offline OCR of image regions. No model downloads at request time."""
from __future__ import annotations

import logging
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass, replace
from threading import Lock

from .pdf_layout import Box, PdfRegion
from .pdf_image_filter import clipped, pixel_key, uniform

log = logging.getLogger(__name__)
_render_lock = Lock()  # PDFium calls must not run concurrently.
OCR_PREFIX = "[OCR] "


@dataclass(frozen=True)
class Line:
    box: Box
    text: str
    score: float
    engine: str = "tesseract"


def _key(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.casefold())


def _areas(page, sparse: bool) -> list[Box]:
    """Work in visible PDF coordinates. Ignore icons, repeated masks and tiny logos."""
    left, top, right, bottom = page.cropbox
    area = (right - left) * (bottom - top)
    candidates = []
    for im in page.images:
        box = clipped(page, im)
        width, height = box[2] - box[0], box[3] - box[1]
        if min(width, height) >= 36 and width * height >= area * (.03 if sparse else .09):
            candidates.append((width * height, box))
    boxes = []
    for _, box in sorted(candidates, reverse=True):
        if any(a <= box[0]+2 and b <= box[1]+2 and c >= box[2]-2 and d >= box[3]-2
               for a, b, c, d in boxes):
            continue
        boxes.append(box)
        if len(boxes) == 4:
            break
    return sorted(boxes, key=lambda b: (b[1], b[0]))


def _keep(line: Line) -> bool:
    text = line.text
    if line.score < (.90 if line.engine == "rapid" else .78):
        return False
    if re.search(r"https?://|www\.|image source:|[=∑∫@{}\\]", text, re.I):
        return False
    if not re.search(r"[A-Za-z]{3}|[\u4e00-\u9fff]{2}", text):
        return False
    return sum(c.isalpha() for c in text) >= .50 * len(text)


def _reading_order(lines: list[Line], width: int) -> list[Line]:
    """Follow nearby aligned lines down a caption before moving across columns."""
    pending = sorted(lines, key=lambda l: (l.box[1], l.box[0]))
    ordered = []
    while pending:
        first = pending[0].box
        row = [l for l in pending if l.box[1] <= first[1] + (first[3]-first[1]) * .45]
        current = min(row, key=lambda l: l.box[0])
        while current:
            pending.remove(current)
            ordered.append(current)
            if len(current.text) < 18:
                break
            x, y, _, bottom = current.box
            current = next((l for l in pending if abs(l.box[0]-x) < width * .055
                            and bottom - 2 <= l.box[1] <= bottom + (bottom-y)*1.35), None)
    return ordered


def _tess_lines(api, image, *, zoom=False) -> list[Line]:
    import tesserocr as tess

    api.SetImage(image)
    api.Recognize()
    iterator = api.GetIterator()
    if not iterator:
        return []
    lines = []
    level = tess.RIL
    for item in tess.iterate_level(iterator, level.TEXTLINE):
        if item.Empty(level.TEXTLINE):
            continue
        value = (item.GetUTF8Text(level.TEXTLINE) or "").strip()
        if not value:
            continue
        score = item.Confidence(level.TEXTLINE) / 100
        box = item.BoundingBox(level.TEXTLINE)
        # In prose, isolate illegible words and inline math rather than guessing
        # variables or promoting low-confidence digits to course evidence.
        if zoom or (score >= .78 and len(value.split()) >= 4):
            words = []
            scores = []
            # Leave the iterator on the last word so the outer TEXTLINE
            # iterator advances to the next line without skipping any text.
            word = item
            while True:
                token = (word.GetUTF8Text(level.WORD) or "").strip()
                confidence = word.Confidence(level.WORD)
                if zoom:
                    if re.search(r"[A-Za-z]", token):
                        words.append(token)
                        scores.append(confidence / 100)
                elif confidence >= 60 and not re.search(r"[=∫∑@{}\\]", token):
                    words.append(token)
                elif words and words[-1] != "[…]":
                    words.append("[…]")
                if word.IsAtFinalElement(level.TEXTLINE, level.WORD) or not word.Next(level.WORD):
                    break
            value = " ".join(words)
            if zoom:
                if len(words) < 3 or min(scores) < .90:
                    continue
                score = min(scores)
        value = re.sub(r"^[{(][a-z][})]\s+", "", value)
        if box and value:
            lines.append(Line(box, value, score))
    return lines


def _rotated(api, image) -> list[Line]:
    from PIL import Image

    results = []
    for line in _tess_lines(api, image.transpose(Image.Transpose.ROTATE_270)):
        if line.score >= .90 and _keep(line):
            a, b, c, d = line.box
            results.append(Line((b, image.height-c, d, image.height-a), line.text, line.score, "tesseract-90"))
    return results


def _small_labels(api, image, raw: list[Line]) -> list[Line]:
    """Retry up to three uncertain, small phrases inside plots, not entire pages."""
    from PIL import Image, ImageOps

    result = []
    attempts = 0
    for line in raw:
        x, y, right, bottom = line.box
        if (line.score >= .78 or right - x > 400 or bottom - y > 90
                or len(re.findall(r"[A-Za-z]{3,}", line.text)) < 2):
            continue
        if attempts >= 3:
            break
        attempts += 1
        crop = image.crop(line.box)
        larger = crop.resize((2 * crop.width, 2 * crop.height), Image.Resampling.LANCZOS)
        for hit in _tess_lines(api, ImageOps.expand(larger, 12, fill="white"), zoom=True):
            if _keep(hit):
                result.append(Line(line.box, hit.text, hit.score, "tesseract-zoom"))
    return result


class PdfOcr:
    def __init__(self, api, hybrid: bool, numeric: bool = False):
        self.api = api
        self.hybrid = hybrid
        self.numeric = numeric
        self.rapid = None
        # PdfOcr lives for one document. Only store crop-local coordinates.
        self._reads = {}

    def rapid_engine(self):
        if self.rapid is None:
            from rapidocr_onnxruntime import RapidOCR
            self.rapid = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
        return self.rapid

    def _diagram(self, image) -> list[Line]:
        from PIL import Image, ImageOps

        lines = []
        uncertain = []
        for points, text, score in self.rapid_engine()(image, use_cls=False)[0] or []:
            xs, ys = zip(*points)
            line = Line((min(xs), min(ys), max(xs), max(ys)), text, float(score), "rapid")
            if _keep(line):
                lines.append(line)
            elif .80 <= score < .90 and re.fullmatch(r"[a-zA-Z0-9-]{3,15}", text):
                uncertain.append(line)
        # Do not lower the confidence cutoff for all acronyms. Require a match
        # from a different engine at a different scale for borderline labels.
        if uncertain:
            small = image.resize((round(image.width*.8), round(image.height*.8)), Image.Resampling.LANCZOS)
            check = _tess_lines(self.api, ImageOps.expand(small, 12, fill="white"))
            confirmed = {_key(l.text) for l in check if l.score >= .60}
            lines.extend(Line(l.box, l.text, l.score, "rapid+tesseract")
                         for l in uncertain if _key(l.text) in confirmed)
        return lines

    def recognize(self, image) -> list[Line]:
        raw = _tess_lines(self.api, image)
        lines = [line for line in raw if _keep(line)]
        # Numerous ticks with very few distinct labels suggest vertical axes.
        ticks = sum(bool(re.fullmatch(r"[0-9. -]+", l.text)) for l in raw)
        if ticks >= 6:
            if len({_key(l.text) for l in lines}) <= 3:
                lines.extend(_rotated(self.api, image))
            lines.extend(_small_labels(self.api, image, raw))
        elif self.hybrid and raw and not any(len(_key(l.text)) >= 18 for l in lines):
            try:
                alternate = self._diagram(image)
                if len({_key(l.text) for l in alternate}) >= max(1, len({_key(l.text) for l in lines})):
                    # Prefer the spacing from Tesseract where the engines agree.
                    spaced = {_key(l.text): l.text for l in lines if " " in l.text}
                    lines = [Line(l.box, spaced.get(_key(l.text), l.text), l.score, l.engine)
                             for l in alternate]
            except Exception:
                self.hybrid = False
                log.warning("Diagram OCR unavailable, retaining Tesseract output", exc_info=True)
        return _reading_order(lines, image.width)

    def regions(self, page, native: str) -> list[PdfRegion]:
        areas = _areas(page, len(native.strip()) < 80)
        if not areas:
            return []
        # Rasterize once per page. Cap the longest edge even for oversized scans.
        dpi = min(180, 72 * 2400 / max(page.width, page.height))
        with _render_lock:
            raster = page.to_image(resolution=dpi, antialias=True).original
        x0, y0, x1, y1 = page.cropbox
        sx, sy = raster.width/(x1-x0), raster.height/(y1-y0)
        seen = {_key(s) for s in native.splitlines()}
        source = _key(native)
        output = []
        def project(rect):
            u, v, w, h = rect
            return (x0+(left+u)/sx, y0+(top+v)/sy, x0+(left+w)/sx, y0+(top+h)/sy)

        for a, b, c, d in areas:
            left, top, right, bottom = (int((a-x0)*sx), int((b-y0)*sy), int((c-x0)*sx), int((d-y0)*sy))
            if min(right-left, bottom-top) < 20:
                continue
            crop = raster.crop((left, top, right, bottom))
            if uniform(crop):
                continue
            fingerprint = (self.hybrid, self.numeric, pixel_key(crop))
            if fingerprint in self._reads:
                lines, checks = self._reads[fingerprint]
            else:
                try:
                    lines = self.recognize(crop)
                except Exception:
                    log.warning("Skipping one image on page %s", page.page_number, exc_info=True)
                    continue
                checks = ()
                cacheable = True
                if self.numeric and self.hybrid:
                    try:
                        from .pdf_numeric import enhance
                        lines, checks = enhance(self, crop, lines)
                    except Exception:
                        cacheable = False
                        log.warning("Numeric OCR skipped on page %s", page.page_number, exc_info=True)
                if cacheable and len(self._reads) < 256:
                    self._reads[fingerprint] = (lines,checks)
            output.extend(replace(c, bbox=project(c.bbox)) for c in checks)
            for line in lines:
                box = project(line.box)
                if line.engine.startswith("numeric-"):
                    # Preserve identical rows at different positions, signs, unit case and decimals.
                    key = (line.text, tuple(round(n) for n in box))
                    if key in seen:
                        continue
                else:
                    key = _key(line.text)
                    if key in seen or (len(key) >= 8 and key in source):
                        continue
                seen.add(key)
                output.append(PdfRegion("ocr", box, line.text, line.engine, round(line.score, 4)))
        return output


def paragraphs(regions: list[PdfRegion]) -> list[str]:
    """Join wrapped prose, but never join two columns or neighboring graph labels."""
    result = []
    previous = None
    for region in regions:
        if region.kind != "ocr":
            continue
        if region.engine.startswith("numeric-"):
            result.append(region.text)
            previous = None
            continue
        x, y, _, _ = region.bbox
        if previous:
            px, py, _, bottom = previous.bbox
            height = bottom - py
            if (len(previous.text) >= 18 and abs(x - px) <= height * 2
                    and bottom - 1 <= y <= bottom + height * 1.35):
                sep = "" if result[-1].endswith("-") else " "
                result[-1] += sep + region.text
                previous = region
                continue
        result.append(region.text)
        previous = region
    return result


@contextmanager
def open_pdf_ocr():
    """One local OCR session per document. Preserve V1 when disabled or unavailable."""
    mode = os.getenv("KBOT_PDF_OCR", "off").strip().lower()
    if mode not in {"tesseract", "hybrid", "numeric"}:
        yield None
        return
    try:
        import tesserocr as tess
        api = tess.PyTessBaseAPI(path=os.environ["KBOT_TESSDATA"], lang="eng", psm=tess.PSM.SPARSE_TEXT)
    except (ImportError, KeyError, RuntimeError, OSError):
        log.warning("PDF OCR unavailable. Check tesserocr and KBOT_TESSDATA. Using native PDF text.", exc_info=True)
        yield None
        return
    try:
        yield PdfOcr(api, mode in {"hybrid", "numeric"}, numeric=mode == "numeric")
    finally:
        api.End()
