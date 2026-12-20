"""Local V2.3 review queue and deterministic crops. This module never calls Coze."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from io import BytesIO
import json
import math

from .pdf_layout import Box
from .pdf_crop import CropInfo, formula_complexity, refine, snap_edges
from .pdf_image_filter import pixel_key, uniform
from .pdf_ocr import _render_lock

KINDS = {"formula", "cell", "unit", "text"}
MODES = ("single", "multi", "stitch", "pairs")
DEFAULT_MODE = "stitch"
MAX_TARGETS = 4
MAX_PIXELS = 1_600_000
MAX_BYTES = 4_000_000
GAP = 16
# Local pilot thresholds, in pixels. Never resize glyphs to pass a gate.
# (max input edge, max input area, max canvas area)
PACK_LIMITS = {4: (800, 160_000, 640_000), 2: (1200, 400_000, 960_000)}
MAX_CANVAS_EDGE = 1600
MAX_EXTRA_AREA = 0.35


def capacity(size, complexity=()):
    """Maximum eligible group size before checking layout, gaps and companions."""
    if not complexity:
        for n in (4, 2):
            edge, area, _ = PACK_LIMITS[n]
            if max(size) <= edge and math.prod(size) <= area:
                return n
    return 1


@dataclass(frozen=True)
class Target:
    page: int
    bbox: Box
    kind: str
    reason: str = "manual"


def review_targets(pages) -> list[Target]:
    """Consume parse_document's diagnostics without changing any ParsedPage."""
    targets = []
    for page in pages:
        for region in page.pdf_regions:
            if region.kind == "math_review":
                kind = "formula"
            elif (region.kind == "ocr_check" and region.role in {"cell", "unit"}
                  and region.reason in {"disagreement", "low_score", "sum_mismatch"}):
                kind = region.role
            else:
                continue
            targets.append(Target(page.page, tuple(region.bbox), kind, region.reason))
    return sorted(dict.fromkeys(targets), key=lambda t: (t.page, t.bbox[1], t.bbox[0]))


@dataclass(frozen=True)
class Batch:
    targets: tuple[Target, ...]
    layout: str
    images: tuple[bytes, ...]
    sizes: tuple[tuple[int, int], ...]
    crop_sizes: tuple[tuple[int, int], ...] = ()
    crop_info: tuple[CropInfo, ...] = ()

    def instruction(self) -> dict:
        # This is the entire user text. Local coordinates, filename and OCR guesses stay local.
        return {"layout": self.layout, "items": [
            {"id": name, "kind": t.kind} for name, t in zip("ABCD", self.targets)
        ]}

    def manifest(self) -> dict:
        return {"request": self.instruction(), "local": [asdict(t) for t in self.targets],
                "images": [{"width": w, "height": h, "bytes": len(data),
                            "sha256": sha256(data).hexdigest()}
                           for data, (w, h) in zip(self.images, self.sizes)]}


def _rectangle(page, target):
    if target.kind not in KINDS or len(target.bbox) != 4 or not all(map(math.isfinite, target.bbox)):
        raise ValueError("Invalid region type or coordinates")
    x0, y0, x1, y1 = page.cropbox
    a, b, c, d = target.bbox
    if not (x0 <= a < c <= x1 and y0 <= b < d <= y1):
        raise ValueError("Region must lie inside the visible CropBox")
    # Glyph-based boxes can miss the top of an accent or the tail of a subscript.
    pad = 0 if target.reason == "manual" else (9 if target.kind == "formula" else 1.5)
    rect = max(x0, a-pad), max(y0, b-pad), min(x1, c+pad), min(y1, d+pad)
    if (rect[2]-rect[0])*(rect[3]-rect[1]) > .35*(x1-x0)*(y1-y0):
        raise ValueError("Select a smaller region (maximum 35% of a page)")
    return rect


def inspect_crops(pdf, targets, *, smart=True):
    import pdfplumber

    with pdfplumber.open(BytesIO(pdf)) as document:
        raster = None
        last_page = None
        for target in targets:
            if type(target.page) is not int or not 1 <= target.page <= len(document.pages):
                raise ValueError("Invalid PDF page")
            page = document.pages[target.page - 1]
            baseline = _rectangle(page, target)
            x0, y0, x1, y1 = page.cropbox
            if target.page != last_page:
                dpi = min(216, 72 * 3200 / max(page.width, page.height))
                with _render_lock:
                    raster = page.to_image(resolution=dpi, antialias=True).original
                last_page = target.page
            sx, sy = raster.width/(x1-x0), raster.height/(y1-y0)
            def to_px(bounds):
                a,b,c,d = bounds
                return (math.floor((a-x0)*sx), math.floor((b-y0)*sy),
                        math.ceil((c-x0)*sx), math.ceil((d-y0)*sy))

            box = to_px(baseline)
            info = CropInfo(baseline)
            if smart and target.kind == "formula" and target.reason != "manual":
                info = refine(page, target.bbox, baseline)
                initial = to_px(info.bbox)
                core = to_px(info.required or target.bbox)
                final, warnings = snap_edges(raster,initial,core,round(10*min(sx,sy)))
                area = (final[2]-final[0])*(final[3]-final[1])
                if area > min(MAX_PIXELS, .35*raster.width*raster.height):
                    info = CropInfo(baseline, warnings=("expansion_limit",))
                else:
                    box = final
                    updates = info.changes + (("edge_adjusted",) if initial != final else ())
                    bounds = (x0+box[0]/sx, y0+box[1]/sy, x0+box[2]/sx, y0+box[3]/sy)
                    info = replace(info,bbox=bounds,changes=updates,warnings=info.warnings+warnings)
            w, h = box[2]-box[0], box[3]-box[1]
            if min(w, h) < 16 or max(w, h) > 100*min(w, h) or w*h > MAX_PIXELS:
                raise ValueError("Region is too small, too long or too large. Adjust the box.")
            # Rebuild with pixels only. No source metadata or PDF attachment.
            from PIL import Image
            clean = Image.new("RGB", (w, h), "white")
            clean.paste(raster.crop(box))
            if uniform(clean):
                raise ValueError("Blank region. Check the page and coordinates.")
            if target.kind == "formula":
                info = replace(info, complexity=formula_complexity(page, info))
            yield clean, info


@dataclass(frozen=True)
class Layout:
    name: str
    size: tuple[int, int]
    offsets: tuple[tuple[int, int], ...]


def _layouts(sizes):
    (a, b), (c, d) = sizes[:2]
    if len(sizes) == 2:
        yield Layout("top_bottom", (max(a, c), b+GAP+d), ((0, 0), (0, b+GAP)))
        yield Layout("left_right", (a+GAP+c, max(b, d)), ((0, 0), (a+GAP, 0)))
        return
    (e, f), (g, h) = sizes[2:]
    x, y = max(a, e)+GAP, max(b, d)+GAP
    yield Layout("grid_2x2", (x+max(c, g), y+max(f, h)),
                 ((0, 0), (x, 0), (0, y), (x, y)))


def _eligible_layouts(sizes):
    edge, area, canvas = PACK_LIMITS[len(sizes)]
    if any(max(s) > edge or math.prod(s) > area for s in sizes):
        return
    pixels = sum(map(math.prod, sizes))
    for layout in _layouts(sizes):
        if (max(layout.size) <= MAX_CANVAS_EDGE and math.prod(layout.size) <= canvas
                and math.prod(layout.size) <= pixels*(1 + MAX_EXTRA_AREA)):
            yield layout


def plan_sizes(sizes, allow_grid=True, *, limits=None):
    """Preserve order. Minimize chats, prefer grids on ties, then minimize pixels."""
    n = len(sizes)
    if limits is None:
        limits = [4] * n
    if len(limits) != n or any(k not in (1, 2, 4) for k in limits):
        raise ValueError("Expected one capacity per crop")
    scores = [None] * n + [(0, 0, 0)]
    best = [None] * n
    for i in reversed(range(n)):
        choices = [Layout("single", sizes[i], ((0, 0),))]
        for count in (2, 4) if allow_grid else (2,):
            if i+count <= n and min(limits[i:i+count]) >= count:
                choices.extend(_eligible_layouts(sizes[i:i+count]))
        def score(option):
            calls, grids, pixels = scores[i+len(option.offsets)]
            return calls+1, grids-(option.name == "grid_2x2"), pixels+math.prod(option.size)
        best[i] = min(choices, key=score)
        scores[i] = score(best[i])
    plan = []
    i = 0
    while i < n:
        plan.append(best[i])
        i += len(best[i].offsets)
    return tuple(plan)


def suggest_groups(sizes_by_id, *, allow_grid=True, limits=None):
    """Offline recommendations within one document. Never reorder explicitly selected inputs."""
    if limits is None:
        limits = {k: capacity(s) for k,s in sizes_by_id.items()}
    def rank(key):
        w, h = sizes_by_id[key]
        return (-limits[key], h/w, w)

    def groups(order):
        result = []
        i = 0
        for layout in plan_sizes([sizes_by_id[k] for k in order], allow_grid,
                                 limits=[limits[k] for k in order]):
            n = len(layout.offsets)
            result.append((order[i:i+n], layout))
            i += n
        return result

    def score(plan):
        return (len(plan), -sum(layout.name == "grid_2x2" for _, layout in plan),
                sum(math.prod(layout.size) for _, layout in plan))

    orders = [list(sizes_by_id), sorted(sizes_by_id, key=rank),
              sorted(sizes_by_id, key=lambda k: (-limits[k], sizes_by_id[k]))]
    return min(map(groups, orders), key=score)


def _stitch(crops, layout):
    from PIL import Image, ImageDraw
    if layout.name == "single":
        return crops[0]
    out = Image.new("RGB", layout.size, "white")
    for crop, offset in zip(crops, layout.offsets):
        out.paste(crop, offset)
    draw = ImageDraw.Draw(out)
    x, y = layout.offsets[-1]
    if x:
        draw.line((x-GAP//2, 0, x-GAP//2, out.height), fill="#aaaaaa", width=2)
    if y:
        draw.line((0, y-GAP//2, out.width, y-GAP//2), fill="#aaaaaa", width=2)
    return out


def _batch(targets, layout, crops, crop_sizes=None):
    if sum(w*h for w, h in (im.size for im in crops)) > MAX_PIXELS:
        raise ValueError("Total pixels exceed the per-chat limit")
    images = []
    for crop in crops:
        buf = BytesIO()
        crop.save(buf, format="PNG")
        images.append(buf.getvalue())
    if sum(map(len, images)) > MAX_BYTES:
        raise ValueError("PNG upload budget exceeded")
    sizes = tuple(c.size for c in crops)
    return Batch(tuple(targets), layout, tuple(images), sizes, crop_sizes or sizes)


def prepare(pdf: bytes, targets, mode: str = DEFAULT_MODE, *, smart=True) -> tuple[Batch, ...]:
    """Plan up to four crops without network access, downsampling or reordering."""
    targets = tuple(targets)
    if (mode not in MODES or not 1 <= len(targets) <= MAX_TARGETS
            or len({(t.page, tuple(t.bbox)) for t in targets}) != len(targets)):
        raise ValueError("Select one to four distinct regions and a valid mode")
    if mode == "multi" and len(targets) > 2:
        raise ValueError("The multi control accepts up to two separate images")
    crops, info = zip(*inspect_crops(pdf, targets, smart=smart))
    # A direct automatic pick may bypass the document queue. Refuse to silently
    # send duplicate IDs. Deliberately hand-drawn control boxes keep their IDs.
    if len(crops) > 1 and mode == DEFAULT_MODE:
        seen = set()
        for target, crop in zip(targets, crops):
            if target.reason == "manual":
                continue
            key = (target.kind, pixel_key(crop, trim_white=True))
            if key in seen:
                raise ValueError("Repeated automatic crop. Use --suggest to view the original ID.")
            seen.add(key)
    if mode == "single" or len(crops) == 1:
        return tuple(replace(_batch([t], "single", [c]), crop_info=(item,))
                     for t, c, item in zip(targets, crops, info))
    if mode == "multi":
        return (replace(_batch(targets, "multi", crops), crop_info=info),)
    sizes = tuple(c.size for c in crops)
    limits = [capacity(s, item.complexity) for s, item in zip(sizes, info)]
    batches = []
    i = 0
    for layout in plan_sizes(sizes, allow_grid=mode == "stitch", limits=limits):
        j = i + len(layout.offsets)
        canvas = _stitch(crops[i:j], layout)
        batches.append(replace(_batch(targets[i:j], layout.name, [canvas], sizes[i:j]), crop_info=info[i:j]))
        i = j
    return tuple(batches)


def preview_id(batches) -> str:
    manifests = [b.manifest() for b in batches]
    return sha256(json.dumps(manifests, sort_keys=True).encode()).hexdigest()
