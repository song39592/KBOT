"""Local second pass for numeric labels and ruled grids. All boxes start in crop pixels."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from decimal import Decimal, ROUND_HALF_UP

from .pdf_layout import Box, PdfRegion
from .pdf_ocr import Line

_NUMBER = r"[+-]?[0-9]{1,12}(?:\.[0-9]{1,10})?"
_CELL = re.compile(rf"(?:[<>≤≥]?{_NUMBER}|{_NUMBER}-[0-9]+(?:\.[0-9]+)?)")
_UNIT = re.compile(rf"({_NUMBER})\s*((?:[pnumkMGµ]?)(?:Hz|W|V|A|s|m|F|H|Ω)|dBm|dB|%|°C)")
_CAPTION = re.compile(rf"((?:(?:[A-Za-z][A-Za-z-]+|[Aa]) +){{2,12}}[A-Za-z]) *= *({_NUMBER})")
_DASHES = str.maketrans("−–—", "---")


@dataclass(frozen=True)
class Check(PdfRegion):
    """Diagnostic only. Neither the raw reads nor rejected candidates enter text."""
    role: str = ""
    row: int | None = None
    column: int | None = None
    tesseract: str = ""
    tess_score: float = 0
    rapid: str = ""
    rapid_score: float = 0
    reason: str = ""


@dataclass
class Patch:
    image: object
    box: Box
    role: str
    row: int | None = None
    column: int | None = None


def _canonical(text, role):
    value = text.strip().translate(_DASHES)
    if role == "caption":
        value = re.sub(r"^\([a-z]\)\s*", "", value)
        match = _CAPTION.fullmatch(value)
        return " = ".join(match.groups()) if match else ""
    if role == "unit":
        match = _UNIT.fullmatch(value)
        return " ".join(match.groups()) if match else ""
    if role == "header":
        if re.fullmatch(r"[A-Za-z-]{3,}(?: [A-Za-z-]{2,}){0,3}(?: ?\([a-zA-ZµΩ%]{1,6}\))?", value):
            return re.sub(r"(?<! )\(", " (", value)
        return ""
    if value.lower() == "total":
        return "total"
    # Spaces between digits can mean a dropped decimal or two distinct cells.
    value = re.sub(r"\s*-\s*", "-", value)
    return value if _CELL.fullmatch(value) else ""


def _check(patch, tess, rapid):
    first, a = tess
    second, b = rapid
    left, right = (_canonical(x, patch.role) for x in (first, second))
    if not left or not right:
        reason = "unsupported"
    elif left != right:
        reason = "disagreement"
    elif not (.80 <= a <= 1 and .90 <= b <= 1):
        reason = "low_score"
    else:
        reason = "agreed"
    return Check("ocr_check", patch.box, left if reason == "agreed" else "",
                 "numeric", round(min(a, b), 4), patch.role, patch.row, patch.column,
                 first, round(a, 4), second, round(b, 4), reason)


def _read(engine, patches):
    import cv2
    from PIL import Image
    import tesserocr as tess

    if not patches:
        return []
    images = [cv2.cvtColor(p.image, cv2.COLOR_GRAY2BGR) for p in patches]
    other = engine.rapid_engine().text_rec(images)[0]
    if len(other) != len(patches):
        raise ValueError("Incomplete OCR batch")
    checks = []
    api = engine.api
    original = api.GetPageSegMode()
    try:
        api.SetPageSegMode(tess.PSM.SINGLE_LINE)
        for patch, (value, score) in zip(patches, other):
            api.SetImage(Image.fromarray(patch.image))
            result = (api.GetUTF8Text().strip(), api.MeanTextConf()/100)
            checks.append(_check(patch, result, (value, float(score))))
    finally:
        api.SetPageSegMode(original)
    return checks


def _slanted(gray):
    """Join character-sized components along a diagonal, then deskew each line."""
    import cv2
    import numpy as np

    _, labels, stats, _ = cv2.connectedComponentsWithStats((gray < 150).astype("uint8"))
    w, h, area = stats[:, 2:].T
    glyphs = ((w >= 2) & (h >= 2) & (w <= 54) & (h <= 54) & (area > 4))
    glyphs[0] = False
    ink = glyphs.astype("uint8")[labels]
    for direction in (-1, 1):
        kernel = np.eye(17, dtype="uint8")[::direction].copy()
        mask = cv2.dilate(ink, cv2.dilate(kernel, np.ones((3, 3), np.uint8)))
        groups = []
        for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
            (x, y), (a, b), angle = cv2.minAreaRect(contour)
            if a < b:
                a, b, angle = b, a, angle-90
            # minAreaRect can describe the same axis with a 180 degree offset.
            angle = (angle + 90) % 180 - 90
            if abs(angle-45*direction) <= 18 and 75 <= a <= 520 and 14 <= b <= 75 and a >= 3*b:
                groups.append((x, y, a, b, angle))
        if not 2 <= len(groups) <= 24:
            continue
        for x, y, a, b, angle in sorted(groups):
            if sum(abs(g[4]-angle) <= 4 for g in groups) < 2:
                continue
            # Thin labels need a little whitespace at either end.
            width, height = (round(a-6), round(b+4)) if b < 21 else (round(a-9), round(b+2))
            matrix = cv2.getRotationMatrix2D((x, y), angle, 1)
            matrix[:, 2] += [width/2-x, height/2-y]
            patch = cv2.warpAffine(gray, matrix, (width, height),
                                   borderValue=255, flags=cv2.INTER_CUBIC)
            rect = cv2.boxPoints(((x, y), (width, height), angle))
            u, v, dw, dh = cv2.boundingRect(rect)
            box = (max(0, u), max(0, v), min(gray.shape[1], u+dw), min(gray.shape[0], v+dh))
            yield Patch(patch, box, "unit")


def _axes(mask, axis):
    import numpy as np

    hits = np.flatnonzero(mask.mean(axis=axis) > .40)
    runs = np.split(hits, np.flatnonzero(np.diff(hits) > 1)+1)
    return [int(np.median(run)) for run in runs if 0 < len(run) <= 9]


def _grid(gray):
    """Require a small grid with continuous borders. Allow a partial final row."""
    import cv2
    import numpy as np

    ink = gray < 180
    xs, ys = _axes(ink, 0), _axes(ink, 1)
    if not (3 <= len(xs) <= 10 and 4 <= len(ys) <= 21 and (len(xs)-1)*(len(ys)-1) <= 96):
        return None
    if min(np.diff(xs)) < 30 or min(np.diff(ys)) < 21:
        return None
    if any(ink[y, xs[0]:xs[-1]].mean() < .85 for y in ys[:-1]):
        return None
    if any(ink[ys[0]:ys[-2], x].mean() < .85 for x in xs):
        return None
    parts = []
    for row, (y, bottom) in enumerate(zip(ys, ys[1:])):
        for col, (x, right) in enumerate(zip(xs, xs[1:])):
            if min(ink[bottom, x:right].mean(), ink[y:bottom, x].mean(),
                   ink[y:bottom, right].mean()) < .85:
                continue
            cell = gray[y+5:bottom-5, x+5:right-5]
            u, v, w, h = cv2.boundingRect((cell < 155).astype("uint8"))
            if w < 2 or h < 5:
                continue
            patch = cv2.copyMakeBorder(cell[v:v+h, u:u+w], 6, 6, 7, 7,
                                       cv2.BORDER_CONSTANT, value=255)
            parts.append(Patch(patch, (x, y, right, bottom), "header" if not row else "cell", row, col))
    return xs, ys, parts


def _total_matches(values, printed):
    # Compare to the printed precision. Never supply or correct a missing total.
    if not values or not all(re.fullmatch(_NUMBER, v) for v in [*values, printed]):
        return False
    target = Decimal(printed)
    return sum(map(Decimal, values)).quantize(target, rounding=ROUND_HALF_UP) == target


def _inside(line, box):
    x, y, right, bottom = line.box
    return box[0] <= (x+right)/2 <= box[2] and box[1] <= (y+bottom)/2 <= box[3]


def _table(lines, xs, ys, checks):
    """Bind numbers to ordered columns. Reject incomplete rows instead of shifting cells."""
    cols = range(len(xs)-1)
    cells = {(c.row, c.column): c for c in checks if c.text}
    headers = [cells.get((0, j)) for j in cols]
    if not any(headers):
        return lines, checks
    output = []
    emitted = set()
    data = []
    for i in range(1, len(ys)-1):
        row = [cells.get((i, j)) for j in cols]
        available = [c for c in row if c]
        if not available:
            continue
        if any(c.text == "total" for c in available):
            if i != len(ys)-2 or len(available) != 2 or available[0].text != "total":
                continue
            total = available[1]
            if total.column != available[0].column + 1 or len(data) != i-1:
                continue
            if not _total_matches([r[total.column].text for r in data], total.text):
                checks = [replace(c, text="", reason="sum_mismatch") if c == total else c for c in checks]
                continue
            value = "total " + total.text
        elif all(row):
            data.append(row)
            value = " | ".join(c.text for c in row)
        else:
            continue
        emitted.add(i)
        box = (available[0].bbox[0], ys[i], available[-1].bbox[2], ys[i+1])
        output.append(Line(box, value, min(c.confidence for c in available), "numeric-row"))
    if len(data) < 2:
        return lines, checks
    checks = [replace(c, text="", reason="incomplete_row")
              if c.text and c.row and c.row not in emitted else c for c in checks]
    names = []
    for j, item in enumerate(headers):
        if item:
            names.append(item.text)
            continue
        # Preserve a shared word, never promote a guessed subscript from a formula header.
        raw = next((c for c in checks if not c.row and c.column == j), None)
        token = raw.tesseract.split()[:1] if raw else []
        if token and token == raw.rapid.split()[:1] and re.fullmatch(r"[a-zA-Z-]{4,}", token[0]):
            names.append(token[0] + " […]")
        else:
            names.append("[…]")
    heading = Line((xs[0], ys[0], xs[-1], ys[1]), " | ".join(names),
                   min(c.confidence for c in headers if c), "numeric-header")
    rect = (xs[0], ys[0], xs[-1], ys[-1])
    return [l for l in lines if not _inside(l, rect)] + [heading, *output], checks


def enhance(engine, image, lines):
    import numpy as np

    gray = np.asarray(image.convert("L"))
    checks = []
    grid = _grid(gray)
    if grid and grid[2]:
        xs, ys, parts = grid
        lines, checks = _table(lines, xs, ys, _read(engine, parts))
    candidates = list(_slanted(gray))
    for line in lines:
        if not re.search(r"\b[A-Za-z] \[…\](?: [+-]?[0-9.]+)?$", line.text):
            continue
        x, y, right, bottom = map(int, line.box)
        crop = gray[max(0, y-5):bottom+5, max(0, x-5):right+5]
        if crop.size:
            candidates.append(Patch(crop, line.box, "caption"))
    for check in _read(engine, candidates[:32]):
        checks.append(check)
        if check.role == "caption":
            # Do not let an unverified trailing digit leak through the prose pass.
            lines = [replace(l, text=l.text.split("[…]")[0]+"[…]") if l.box == check.bbox else l
                     for l in lines]
        if not check.text:
            continue
        lines = [l for l in lines if l.box != check.bbox]
        lines.append(Line(check.bbox, check.text, check.confidence, "numeric-"+check.role))
    return lines, checks
