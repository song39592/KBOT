"""Bounded, geometry-first refinement for automatic formula crops (PDF points)."""
from __future__ import annotations

from dataclasses import dataclass
from statistics import median

from .pdf_layout import Box
from .pdf_math import _bounds, _candidates, _math_face


@dataclass(frozen=True)
class CropInfo:
    bbox: Box
    changes: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    required: Box | None = None
    complexity: tuple[str, ...] = ()


def formula_complexity(page, info):
    """Positive evidence for a private canvas. Never guess the equation or drop it."""
    chars = [c for c in page.chars if c["text"].strip() and _inside(c, info.bbox)]
    reasons = [k for k in ("linked_steps", "accent_row") if k in info.changes]
    if not chars:
        return tuple(reasons)
    # Include Symbol font's legacy bracket pieces as well as Unicode matrix brackets.
    symbols = {c["text"] for c in chars}
    # SymbolMT may use F000 + legacy character code instead of Unicode.
    symbol_pieces = {c["text"] for c in chars if "symbol" in c.get("fontname","").lower()}
    if (symbols.intersection("⎡⎢⎣⎤⎥⎦⎧⎨⎩⎫⎬⎭\uf8e9\uf8ea\uf8eb\uf8f9\uf8fa\uf8fb")
            or symbol_pieces.intersection("\uf0e9\uf0ea\uf0eb\uf0ec\uf0ed\uf0ee\uf0f9\uf0fa\uf0fb\uf0fc\uf0fd\uf0fe")):
        reasons.append("stacked_brackets")
    if len(chars) >= 36:
        reasons.append("many_glyphs")
    em = max(1., median(c["size"] for c in chars))
    equals = [c["top"] for c in chars if c["text"] in ("=", "\uf03d")]
    if equals and max(equals) - min(equals) >= .8 * em:
        reasons.append("multirow_equals")
    # Require both rows of a fraction. Count a line with coincident outlines once.
    bars = []
    for obj in page.lines + page.rects + page.curves:
        if obj["height"] > .13 * em or obj["width"] < .6 * em or not _inside(obj, info.bbox):
            continue
        x, y, u, _ = _box(obj)
        if any(max(abs(a-x), abs(b-y), abs(c-u)) < .15*em for a,b,c in bars):
            continue
        centers = [((g["top"]+g["bottom"])/2 - y)/em for g in chars
                   if x <= (g["x0"]+g["x1"])/2 <= u]
        if any(-1.8 < t < -.2 for t in centers) and any(.2 < t < 1.8 for t in centers):
            bars.append((x, y, u))
            if len(bars) >= 2:
                reasons.append("multiple_fractions")
                break
    return tuple(reasons)


def _union(a, b):
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def _box(obj):
    return obj["x0"], obj["top"], obj["x1"], obj["bottom"]


def _inside(char, box):
    a,b,c,d = _box(char)
    return box[0] <= (a+c)/2 <= box[2] and box[1] <= (b+d)/2 <= box[3]


def _area(box):
    return (box[2]-box[0])*(box[3]-box[1])


def _clip(box, bounds):
    return (max(box[0],bounds[0]), max(box[1],bounds[1]),
            min(box[2],bounds[2]), min(box[3],bounds[3]))


def _join(page, seed, em, bars):
    """Only join math runs linked by a leading equals sign; never join by proximity alone."""
    runs = []
    for run in _candidates(page.chars):
        if len(run) >= 3:
            bounds = _bounds(run)
            if bounds[3] >= seed[1]-em and bounds[1] <= seed[3]+em:
                runs.append((bounds, min(run,key=lambda c:c["x0"])["text"] == "="))
    if len(runs)>64 or not any(r == seed for r,_ in runs):
        return seed
    # Aligned continuations on one line, including fragments in different math fonts.
    links = []
    for i,(a,lead_a) in enumerate(runs):
        for j,(b,lead_b) in enumerate(runs):
            if i == j or not lead_b:
                continue
            if (0 <= b[0]-a[2] <= 1.55*em and
                    abs((a[1]+a[3])-(b[1]+b[3])) <= em):
                links.append((a,b))
            # Stacked fraction steps: both lines start with '=' and have a fraction bar.
            elif (lead_a and a[1] < b[1] and -.35*em <= b[1]-a[3] <= .4*em
                  and a[0] <= b[0] and b[2] <= a[2]
                  and all(any(x[0] < (u+w)/2 < x[2] and x[1] < v < x[3]
                              for u,v,w,_ in bars) for x in (a,b))):
                links.append((a,b))
    merged = {seed}
    for _ in range(2):
        for a,b in links:
            if a in merged or b in merged:
                merged.update([a,b])
    box = seed
    for r in merged:
        box = _union(box,r)
    return box


def _occluded(lines, box, em):
    """A diagonal crossing the text band is evidence for review, not an erasure mask."""
    a,b,c,d = box
    for line in lines:
        x,y,u,v = _box(line)
        if (y < b and v > d and .1*em < u-x < 6*em and
                a < (x+u)/2 < c and (line.get("linewidth") or 0) >= .055*em):
            return True
    return False


def refine(page, seed, fallback):
    seed = tuple(seed)
    chars = [c for c in page.chars if c["text"].strip()]
    core = [c for c in chars if _inside(c,seed)]
    if not core:
        return CropInfo(fallback, warnings=("no_glyph_anchor",))
    em = max(4., min(64.,median(c["size"] for c in core)))
    drawings = page.lines + page.rects + page.curves
    bars = [_box(x) for x in drawings if x["height"] <= .13*em and x["width"] >= .65*em]
    box = _join(page,seed,em,bars)
    changes = ["linked_steps"] if box != seed else []
    if changes:
        em = max(4., min(64.,median(c["size"] for c in chars if _inside(c,box))))
    warnings = []
    a,b,c,d = box
    # An adjoining fraction can be entirely outside the initial math-font run.
    members = sorted((g for g in chars if _inside(g,box)),key=lambda g:g["x0"])
    for u,v,w,_ in bars:
        touches = ((members[0]["text"] == "=" and 0 <= a-w < .8*em) or
                   (members[-1]["text"] == "=" and 0 <= u-c < .8*em) or
                   (a <= u < c < w <= c+1.5*em))
        if not (touches and 1.1*em < w-u < 8*em and abs(v-(b+d)/2)<.65*em):
            continue
        rows = [g for g in chars if _inside(g,(u,v-1.5*em,w,v+1.5*em))]
        if (any(g["bottom"] <= v+.25*em for g in rows) and
                any(g["top"] >= v-.25*em for g in rows) and
                all(g["text"] != "=" for g in rows)):
            box = _union(box,_bounds(rows))
            changes.append("adjacent_fraction")
    # Long accents/overbraces in legacy PDFs are often built from symbol-font fragments.
    accents = [g for g in chars if a <= g["x0"] < c and b-.2*em <= g["bottom"] <= b+.18*em
               and (_math_face(g) or "mt-extra" in g["fontname"].lower()) and g["size"] >= .7*em]
    if len(accents) >= 3 and all(len(g["text"])==1 and 0xe000<=ord(g["text"])<=0xf8ff for g in accents):
        box = _union(box,_bounds(accents))
        changes.append("accent_row")
    a,b,c,d = box
    # A short name or a closing symbol sometimes sits in a prose or Symbol font.
    for left in (True,False):
        edge = a if left else c
        candidates = [g for g in chars if b <= (g["top"]+g["bottom"])/2 <= d
                      and .42*em <= g["size"] <= 1.42*em
                      and (g["x1"] <= edge+.1 if left else g["x0"] >= edge-.1)]
        if not candidates:
            continue
        adjacent = min(candidates,key=lambda g:abs(edge-g["x1" if left else "x0"]))
        gap = edge-adjacent["x1"] if left else adjacent["x0"]-edge
        if gap > .55*em or adjacent["text"] in ("=",",",".",":",";"):
            continue
        if not _math_face(adjacent):
            if not left or not adjacent["text"].isalpha():
                continue
            # Do not pull in the last letter of a neighbouring prose word.
            if len(adjacent["text"])!=1 or any(-.15*em <= adjacent["x0"]-g["x1"] < .22*em and g["text"].isalpha()
                   for g in candidates if g != adjacent):
                continue
        box = _union(box,_box(adjacent))
        changes.append("left_glyph" if left else "right_glyph")
    # Include nearby bracket outlines and overhanging fraction bars, but not diagram lines.
    a,b,c,d = box
    for shape in page.curves + page.rects:
        u,v,w,z = _box(shape)
        if not (a-.65*em <= u and w <= c+.65*em and b-.55*em <= v and z <= d+.55*em):
            continue
        if (.12*em < w-u < .6*em and .55*em <= z-v <= 1.8*em) or (z-v < .12*em and w-u > em):
            box = _union(box,(u,v,w,z))
    if _occluded(page.lines,box,em):
        warnings.append("crossing_line")
    pad = min(12., max(4., .45*em))
    # Preserve the original 9pt margin where it already encloses the recovered strokes.
    expanded = (box[0]-pad,box[1]-pad,box[2]+pad,box[3]+pad)
    proposed = list(fallback)
    for i,sign in enumerate((-1,-1,1,1)):
        if "linked_steps" in changes or sign*(fallback[i]-box[i]) < .15*em:
            proposed[i] = expanded[i]
    proposed = _clip(proposed,page.cropbox)
    limit = 20 if "linked_steps" in changes else 12
    if (_area(proposed) > min(.35*_area(page.cropbox), 6*_area(fallback))
            or any(abs(x-y)>max(limit*em,seed[2]-seed[0]) for x,y in zip(proposed,fallback))):
        return CropInfo(fallback, warnings=("expansion_limit",))
    if proposed != fallback and not changes:
        changes.append("vector_extent")
    return CropInfo(proposed,tuple(changes),tuple(warnings),box)


def snap_edges(image, box, core, radius):
    """Seek a clean seam around an inked cut. Never crop inside the required glyph box."""
    from PIL import ImageOps
    radius = max(3, min(48, radius))
    x,y,u,v = box
    left,top = max(0,x-radius), max(0,y-radius)
    roi = ImageOps.grayscale(image.crop((left,top,min(image.width,u+radius),min(image.height,v+radius))))
    hist = roi.histogram()
    bg = max(range(256),key=hist.__getitem__)
    if hist[bg] < roi.width*roi.height*.26:
        return box, ("complex_background",)
    ink = roi.point([255 if abs(k-bg)>55 else 0 for k in range(256)])
    result = list(box)
    flags = []
    for i in (1,3,0,2):
        vertical = i%2 == 0
        sign = -1 if i<2 else 1
        offset = left if vertical else top
        w,h = ink.size
        a,b,c,d = result
        crop = (0,b-top,w,d-top) if vertical else (a-left,0,c-left,h)
        profile = ink.crop(crop).getprojection()[0 if vertical else 1]
        end = result[i]-offset-(1 if sign==1 else 0)
        def clear(idx):
            return 1 <= idx < len(profile)-1 and not any(profile[idx-1:idx+2])
        if clear(end):
            continue
        # Prefer the trailing whitespace just inside the padding when a neighbouring
        # row intrudes. If the seed itself reaches the cut, search outwards.
        margin = max(0,sign*(result[i]-core[i])-2)
        inner = next((k for k in range(1,min(radius,margin)+1) if clear(end-sign*k)),None)
        outer = next((k for k in range(1,radius) if clear(end+sign*k)),None)
        if inner is not None:
            result[i] -= sign*inner
        elif outer is not None:
            result[i] += sign*outer
        else:
            flags.append("ink_at_edge")
    return tuple(result), tuple(dict.fromkeys(flags))
