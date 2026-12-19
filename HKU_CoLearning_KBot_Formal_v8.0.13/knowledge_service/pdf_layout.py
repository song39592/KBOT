"""Geometric PDF extraction. Coordinates are pdfplumber (left, top, right, bottom)."""
from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any


Box = tuple[float, float, float, float]
Chars = list[dict]
log = logging.getLogger(__name__)


def visible_title_chars(page: Any, chars: Chars) -> Chars:
    """Discard an overpainted header only in a flat, unrotated slide layout.

    A later filled band and a replacement title must coincide. Confirm the old
    lettering outside the new line is actually hidden in the rendered page.
    """
    if getattr(page, "rotation", 0) or not hasattr(page, "layout"):
        return chars
    try:
        from pdfminer.layout import LTChar, LTRect
        objects = list(page.layout)
        letters = [(i, obj) for i, obj in enumerate(objects) if isinstance(obj, LTChar)]
        if len(letters) != len(chars) or len(letters) > 8000:
            return chars
        bands = [(i, obj) for i, obj in enumerate(objects) if isinstance(obj, LTRect)
                 and obj.fill and obj.width >= page.width * .45 and obj.y0 >= page.height * .65
                 and .025 * page.height <= obj.height <= .17 * page.height]
        if not bands or len(bands) > 12:
            return chars
        image = None
        hidden = set()
        for pos, band in bands:
            inside = [(j, idx, c) for j, (idx, c) in enumerate(letters)
                      if c.x0 >= band.x0 and c.x1 <= band.x1 and c.y0 >= band.y0 and c.y1 <= band.y1]
            old = [(j, c) for j, idx, c in inside if idx < pos]
            new = [c for _, idx, c in inside if idx > pos and c.get_text().strip()]
            if len(old) < 5 or len(new) < 5:
                continue
            if not any(abs(c.y0 - new[0].y0) <= .35 * c.height and abs(c.x0-new[0].x0) < 2*c.height
                       for _, c in old):
                continue
            if image is None:
                from .pdf_ocr import _render_lock
                with _render_lock:
                    image = page.to_image(resolution=72).original.convert("RGB")
            x0, x1 = min(c.x0 for c in new), max(c.x1 for c in new)
            probes = [c for _, c in old if c.get_text().isalpha() and (c.x1 < x0-1 or c.x0 > x1+1)]
            if len(probes) < 3:
                # Check the entire exposed strip above or below the foreground instead.
                top, bottom = max(c.y1 for c in new), min(c.y0 for c in new)
                boxes = [(c.x0, max(top+1, c.y0), c.x1, c.y1) if c.y1-top > bottom-c.y0
                         else (c.x0, c.y0, c.x1, min(bottom-1, c.y1)) for _, c in old
                         if c.get_text().isalpha() and max(c.y1-top, bottom-c.y0) > 5]
            else:
                boxes = [c.bbox for c in probes]
            if len(boxes) < 3:
                continue
            pixels = Counter()
            for x, y, right, high in boxes:
                sample = image.crop((int(x), int(page.height-high), int(right), int(page.height-y)))
                pixels.update(sample.get_flattened_data() if hasattr(sample, "get_flattened_data")
                              else sample.getdata())
            if pixels and pixels.most_common(1)[0][1] >= sum(pixels.values()) * .98:
                hidden.update(j for j, _ in old)
        return [c for j, c in enumerate(chars) if j not in hidden] if hidden else chars
    except Exception:
        log.warning("Could not verify title overlay, keeping original text", exc_info=True)
        return chars


@dataclass(frozen=True)
class PdfRegion:
    kind: str
    bbox: Box
    text: str = ""
    engine: str = ""
    confidence: float | None = None


def _x(c: dict) -> float:
    return (c["x0"] + c["x1"]) / 2


def _y(c: dict) -> float:
    return (c["top"] + c["bottom"]) / 2


def _inside(c: dict, box: Box) -> bool:
    return box[0] <= _x(c) < box[2] and box[1] <= _y(c) < box[3]


def _text_region(chars: Chars) -> PdfRegion:
    from pdfplumber.utils import extract_text

    bbox = (min(c["x0"] for c in chars), min(c["top"] for c in chars),
            max(c["x1"] for c in chars), max(c["bottom"] for c in chars))
    text = extract_text(chars)
    # A larger bullet glyph may land one line above its text. Don't let that
    # text become a spurious page title. Drop encoded tails of wrapped links.
    text = re.sub(r"(?m)^([•◼◦])\s*\n(?=[^•◼◦\s])", r"\1 ", text)
    text = re.sub(r"(?im)^(https?://\S+)\n\S*%[\da-f]{2}\S*$", r"\1", text)
    return PdfRegion("text", bbox, text)


def _column_regions(page: Any, chars: Chars) -> list[PdfRegion]:
    """Use a long central divider only when there is actual prose on both sides."""
    from pdfplumber.utils import extract_words

    rules = [e for e in page.edges if e["orientation"] == "v"
             and page.width * .32 < e["x0"] - page.bbox[0] < page.width * .68
             and e["height"] >= page.height * .20]
    if not rules:
        return []
    divider = min(e["x0"] for e in rules)
    if any(e["x0"] - divider > 5 for e in rules):
        return []
    x = divider
    start, end = min(e["top"] for e in rules), max(e["bottom"] for e in rules)
    # A pair of column labels often sits just above the vertical rule.
    labels = [c for c in chars if start - page.height * .065 < _y(c) < start and c["text"].strip()]
    if (labels and min(_x(c) for c in labels) < x < max(_x(c) for c in labels)
            and all(abs(_x(c) - x) > page.width * .025 for c in labels)):
        start = min(c["top"] for c in labels)
    middle = [c for c in chars if start <= _y(c) < end]
    words = extract_words(middle)
    # An italic or overhanging glyph can extend a point or two into the gutter.
    x = min((w["x0"] for w in words if w["x0"] < divider < w["x1"]), default=divider)
    if divider - x > 3 or any(w["x0"] < x < w["x1"] for w in words):
        return []
    for left in (True, False):
        prose = [w for w in words if (_x(w) < x) == left and len(w["text"]) >= 2]
        if len(prose) < 4 or max(w["top"] for w in prose) - min(w["top"] for w in prose) < 10:
            return []
    groups = ([c for c in chars if _y(c) < start],
              [c for c in middle if _x(c) < x], [c for c in middle if _x(c) >= x],
              [c for c in chars if _y(c) >= end])
    return [_text_region(group) for group in groups if group]


def _style(chars: Chars) -> tuple:
    return Counter((c["fontname"], round(c["size"]), str(c.get("non_stroking_color")))
                   for c in chars).most_common(1)[0][0]


def _table_rows(table: Any, chars: Chars) -> tuple[list[PdfRegion], set[int]]:
    """Claim only characters actually assigned to cells, never an entire page or bbox."""
    from pdfplumber.utils import extract_text

    rows = table.rows
    if len(rows) < 2 or len(rows[0].cells) < 2:
        return [], set()
    used: set[int] = set()
    grid = []
    for row in rows:
        row_chars = [c for c in chars if _inside(c, row.bbox)]
        cells = []
        for box in row.cells:
            if not box:
                continue
            cell = [c for c in row_chars if _inside(c, box)]
            value = " ".join(extract_text(cell).split()) if cell else ""
            if value:
                cells.append((box, value, _style(cell)))
                used.update(map(id, cell))
        if cells:
            grid.append((row.bbox, cells))
    # Reject single-column lists, decorative headings and staggered diagram boxes.
    if len(grid) < 2 or any(len(cells) < 2 for _, cells in grid[:2]):
        return [], set()
    header = grid[0][1]
    # Require visual evidence for a header. A uniform matrix or a table of
    # equations has data in its first row, even if the first column is bold.
    has_header = (len({style for _, _, style in header}) == 1
                  and any(style != header[0][2] for _, _, style in grid[1][1])
                  and all(re.search(r"[^\W\d_]", title) and "=" not in title
                          for _, title, _ in header))
    regions = []
    covered = set()
    if has_header:
        regions.append(PdfRegion("table_header", grid[0][0], " / ".join(title for _, title, _ in header)))
    for bbox, cells in (grid[1:] if has_header else grid):
        if not has_header:
            text = " | ".join(value for _, value, _ in cells)
        else:
            parts = []
            for box, value, _ in cells:
                # Use physical overlap rather than column indices. PowerPoint
                # exports often have extra empty cells on either side of labels.
                titles = [title for h, title, _ in header
                          if min(h[2], box[2]) - max(h[0], box[0]) > 1]
                if len(titles) == 1:
                    covered.add(titles[0])
                    value = f"{titles[0]}: {value}"
                parts.append(value if value.endswith((".", "?", "!", "。")) else value + ".")
            text = " ".join(parts)
        regions.append(PdfRegion("table_row", bbox, text))
    if has_header and any(title not in covered for _, title, _ in header):
        # Don't silently consume an unpaired header in a sparse/merged grid.
        return [], set()
    return regions, used


def layout_regions(page: Any, chars: Chars) -> list[PdfRegion]:
    """Return reading-order regions, or [] to use the standard page extractor."""
    try:
        return _layout_regions(page, chars)
    except Exception:
        log.warning("Using plain text on PDF page %s after layout failure", page.page_number, exc_info=True)
        return []


def _layout_regions(page: Any, chars: Chars) -> list[PdfRegion]:
    tables = page.find_tables()
    remaining = chars
    sections = []
    overlapping = False
    for table in tables:
        try:
            rows, used = _table_rows(table, remaining)
            if not rows:
                geometry = table.rows
                overlapping |= any(a.bbox[3] > b.bbox[1] + 1 for a, b in zip(geometry, geometry[1:]))
        except Exception:
            log.warning("Ignoring malformed table on PDF page %s", page.page_number, exc_info=True)
            continue
        if rows:
            sections.append((table.bbox, rows))
            remaining = [c for c in remaining if id(c) not in used]
    if not sections:
        # Staggered boxes in flow charts can overlap vertically. Group glyphs
        # by PDF drawing order so labels on different layers don't interleave.
        if overlapping:
            from pdfplumber.utils import extract_text

            return [PdfRegion("text", page.bbox, extract_text(chars, layout=True, use_text_flow=True))]
        return _column_regions(page, chars)

    # Keep captions, text beside the table and any text between successive tables.
    result = []
    for box, rows in sorted(sections, key=lambda entry: (entry[0][1], entry[0][0])):
        before = [c for c in remaining if _y(c) < box[1]]
        if before:
            result.append(_text_region(before))
        result.extend(rows)
        remaining = [c for c in remaining if _y(c) >= box[1]]
    if remaining:
        result.append(_text_region(remaining))
    return result
