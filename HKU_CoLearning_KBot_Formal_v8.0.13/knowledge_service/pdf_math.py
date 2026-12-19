"""Geometric recovery of typeset formulae in PDF text layers.

PDF drawing order can group *fonts*, not words. Keep uncertain reconstructions
out of searchable text. Nothing in this module loads models or uses a network.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import groupby
import re
import unicodedata

from .pdf_layout import PdfRegion

MATH_PREFIX = "[MATH] "
_RELATIONS = frozenset("=≠≤≥≈")
_OPERATORS = frozenset("∑∫")
# Additional legacy Symbol encodings. Only used in the math pass.
_SYMBOL = dict(zip("ABCDEFGHIKLMNOPQRSTUWXYZ", "ΑΒΧΔΕΦΓΗΙΚΛΜΝΟΠΘΡΣΤΥΩΞΨΖ"))
_SYMBOL.update(dict(zip("abcdefghiklmnopqrstuwxyz", "αβχδεφγηικλμνοπθρστυωξψζ")))


@dataclass(frozen=True)
class MathRegion(PdfRegion):
    reason: str = ""
    glyph_count: int = 0
    features: tuple[str, ...] = ()


@dataclass(frozen=True)
class Glyph:
    text: str
    left: float
    right: float
    y: float       # PDF baseline, measured from top of page
    size: float
    face: str = ""

    @property
    def x(self):
        return (self.left + self.right) / 2


class Uncertain(ValueError):
    pass


def _glyph(char):
    font = char["fontname"].split("+")[-1].lower()
    value = char["text"]
    if len(value)==1 and 0x1D400 <= ord(value) <= 0x1D7FF:
        # Only normalize the Mathematical Alphanumeric Symbols block. Applying
        # NFKC to ordinary superscripts would flatten the exponent.
        if "BOLD" in unicodedata.name(value, ""):
            font += "-bold"
        value = unicodedata.normalize("NFKC", value)
    if len(value) == 1 and "symbol" in font and 0xF000 <= ord(value) <= 0xF0FF:
        value = _SYMBOL.get(chr(ord(value)-0xF000), value)
    y = char["bottom"] + char["y0"] - char["matrix"][5]
    return Glyph(value, char["x0"], char["x1"], y, char["size"], font)


def _math_face(char):
    face = char.get("fontname", "").split("+")[-1].lower()
    if not char["text"].strip():
        return True
    return ("symbol" in face or "cambria" in face or "mtextra" in face
            or ("timesnewroman" in face and not face.endswith("-boldmt")))


def _bounds(chars):
    return (min(c["x0"] for c in chars), min(c["top"] for c in chars),
            max(c["x1"] for c in chars), max(c["bottom"] for c in chars))


def _is_sum(page, char):
    """Check the printed shape before interpreting a corrupt Cambria cmap.

    A sum has wide horizontal caps and a single chevron between them. The
    same extracted sigma can denote a genuine variable in adjacent formulae.
    """
    from .pdf_ocr import _render_lock

    x, u = char["x0"], char["x1"]
    size = char["size"]
    mid = (char["top"]+char["bottom"])/2
    if not (5 < size < 70 and .48*size < u-x < 1.6*size):
        return False
    half = min(size*1.25, (u-x)*.96)
    box = (x,mid-half,u,mid+half)
    with _render_lock:
        image = page.crop(box).to_image(resolution=144, antialias=True).original.convert("L")
    w,h = image.size
    rows = [[i for i in range(w) if image.getpixel((i,j)) < 165] for j in range(h)]
    # A neighbouring fraction rule may cross the full width of this crop.
    caps = [j for j,row in enumerate(rows) if .61*w <= len(row) < w]
    if not caps or not .90*w < caps[-1]-caps[0] < 1.66*w:
        return False
    def left(t):
        row = rows[round(caps[0]+t*(caps[-1]-caps[0]))]
        return row[0]/w if row else -1
    return (0 <= left(.17) < .36 and 0 <= left(.83) < .36
            and .31 <= left(.50) < .75 and left(.50)>max(left(.17), left(.83))+.10)


def _cambria_runs(items):
    # In Office exports a large sum's bounds can sit on separate lines.
    # Split distant columns first, then grow vertical bands around equations.
    columns = []
    edge = float("-inf")
    for c in sorted(items,key=lambda c:c["x0"]):
        if c["x0"]-edge > 1.25*c["size"]:
            columns.append([])
        columns[-1].append(c)
        edge = max(edge,c["x1"])
    for col in columns:
        if not any(c["text"] in _RELATIONS for c in col):
            continue
        scale = max(c["size"] for c in col)
        anchors = [c for c in col if c["text"] in _RELATIONS and c["size"]>=scale*.8]
        bands = []
        for c in sorted(anchors,key=lambda c:c["top"]):
            if not bands or c["top"]-bands[-1][0]>.35*scale:
                bands.append((c["top"],[]))
        for c in col:
            if bands:
                _, group = min(bands,key=lambda b:abs(c["top"]-b[0]))
                group.append(c)
        for _,group in bands:
            yield group


def _cambria_brackets(curves, bbox, items):
    # A filled square bracket is an eight-corner polygon with a long
    # vertical stroke on one side. Ignore arrows and line art.
    for curve in curves:
        path = curve.get("path", [])
        x, u, height = curve["x0"], curve["x1"], curve["height"]
        if (not curve.get("fill") or x < bbox[0]-15 or u > bbox[2]+15 or height < 3
                or not .12 < (u-x)/height < .37):
            continue
        aligned = [g for g in items if .81 < height/g.size < 1.06 and
                   abs(curve["bottom"]-g.y-.18*g.size)<.09*g.size]
        if not aligned:
            continue
        ref = min(aligned, key=lambda g:abs(g.x-x))
        commands = "".join(p[0] for p in path)
        if commands in ("mlcccclcccch", "mcccclcccch"):
            yield Glyph("(" if path[0][1][0]>(x+u)/2 else ")", x, u, ref.y, ref.size)
            continue
        if commands!="mlllllllh":
            continue
        pts = [p[1] for p in path[:-1]]
        edges = list(zip(pts,pts[1:]+pts[:1]))
        if any(abs(a-c)>.05 and abs(b-d)>.05 for (a,b),(c,d) in edges):
            continue
        stem = [a for (a,b),(_,d) in edges if abs(b-d)>.98*height]
        if len(stem)==1:
            yield Glyph("[" if stem[0]<(x+u)/2 else "]", x, u, ref.y, ref.size)


def _candidates(chars):
    # Across many legacy files a run of math fonts is separated from the
    # surrounding slide by a switch to the prose font. Split distant lines too.
    for math, group in groupby(chars, _math_face):
        if not math:
            continue
        items = [c for c in group if c["text"].strip()]
        if not any(c["text"] in _RELATIONS for c in items):
            continue
        if all("cambriamath" in c["fontname"].lower() for c in items):
            yield from _cambria_runs(items)
            continue
        batch, end = [], 0
        for c in sorted(items, key=lambda c: c["top"]):
            if batch and c["top"] > end + .20*c["size"]:
                yield batch
                batch = []
            batch.append(c)
            end = max(end, c["bottom"])
        if batch:
            yield batch


def _balanced(text):
    stack = []
    closes = {")": "(", "]": "[", "}": "{"}
    for ch in text:
        if ch in "([{":
            stack.append(ch)
        elif ch in closes and (not stack or stack.pop() != closes[ch]):
            return False
    return not stack and text.count("|") % 2 == 0


def _features(text):
    return tuple(name for op, name in (("_{", "subscript"), ("^{", "superscript"),
                                       ("∫", "integral"), ("∑", "sum"),
                                       ("\\frac", "fraction"), ("\\tilde", "accent"))
                 if op in text)


def _validate(text):
    if "[[" in text or "]]" in text:
        raise Uncertain("repeated_delimiter")
    if not _balanced(text):
        raise Uncertain("unbalanced")
    if not text or text[-1] in "=+−-/×⋅≤≥" or text[0] in "=≤≥":
        raise Uncertain("incomplete")
    if re.search(r"[a-zA-Z]{8,}|[=<>]{2}|[+\-−=*/]\)|\(\)|[10]og\(", text):
        raise Uncertain("ambiguous_sequence")
    return text


def _primary(items):
    """Identify the local reference line, preferring full-sized relation signs."""
    plain = [g for g in items if g.text not in _OPERATORS and g.text != "~"]
    if not plain:
        raise Uncertain("no_baseline")
    size = max(g.size for g in plain)
    main = [g for g in plain if g.size >= .82*size]
    ref = next((g for g in main if g.text in _RELATIONS), main[0])
    return ref.y, ref.size


def _limits(items, op, y, size):
    # Limits are stacked over a sum but offset to the right of an integral.
    others = [g for g in items if g != op and g.size >= .79*size and abs(g.y-y) < .18*size]
    left = max((g.right for g in others if g.x < op.x), default=op.left-size*.5)
    right = min((g.left for g in others if g.x > op.x), default=op.right+size)
    if op.text == "∫" or "cambriamath" in op.face:
        left = max(left, op.left)
    else:
        left, right = max(left, op.left-size*.48), min(right, op.right+size*.48)
    stack = [g for g in items if left <= g.x <= right and g.size < size*.80
             and .06*size < abs(g.y-y) < 1.65*size]
    lower = [g for g in stack if g.y > y]
    upper = [g for g in stack if g.y < y]
    if not stack and op.text=="∑" and "cambriamath" in op.face:
        return [], op.text
    if not lower or (op.text=="∫" and not upper):
        raise Uncertain("missing_limit")
    text = op.text + "_{" + _compose(lower, []) + "}"
    if upper:
        text += "^{" + _compose(upper, []) + "}"
    return stack, text


def _fractions(items, bars, y, size, depth):
    pending = list(bars)
    for x, v, right in sorted(bars, key=lambda bar: bar[0]-bar[2]):
        if (x, v, right) not in pending:
            continue
        members = [g for g in items if x <= g.x <= right]
        ref_y, ref_size = y, size
        if abs((y-size*.25)-v) > size*.17:
            # A fraction can be part of an exponent. Collapse that little
            # stack onto the script baseline before assigning the exponent.
            if not members or max(g.size for g in members) >= .76*size:
                continue
            ref_size = max(g.size for g in members)
            ref_y = v + ref_size*.25
        top = [g for g in members if g.y-.25*g.size < v]
        bottom = [g for g in members if g.y-.25*g.size > v]
        if not top or not bottom or len(top)+len(bottom)!=len(members):
            raise Uncertain("ambiguous_bar")
        pending.remove((x, v, right))
        inner = [b for b in pending if x <= b[0] and b[2] <= right]
        a = _compose(top, [b for b in inner if b[1]<v], depth=depth+1)
        b = _compose(bottom, [b for b in inner if b[1]>v], depth=depth+1)
        pending = [bar for bar in pending if bar not in inner]
        items = [g for g in items if g not in members]
        items.append(Glyph("\\frac{"+a+"}{"+b+"}", x, right, ref_y, ref_size))
    return items, pending


def _compose(items, bars, reference=None, depth=0):
    if depth > 4 or not items:
        raise Uncertain("nesting")
    y, size = reference or _primary(items)
    items, bars = _fractions(items, bars, y, size, depth)
    if bars:
        raise Uncertain("unassigned_bar")
    letters = sorted((g for g in items if abs(g.y-y)<size*.075),key=lambda g:g.left)
    for i in range(len(letters)-2):
        word = letters[i:i+3]
        if "".join(g.text for g in word)=="lim":
            limits = [g for g in items if word[0].left <= g.x <= word[-1].right+size*.1
                      and g.size < .8*size and g.y > y]
            if not any(g.text == "→" for g in limits):
                raise Uncertain("limit")
            symbol = "lim_{" + _compose(limits, [], depth=depth+1) + "}"
            items = [g for g in items if g not in word+limits]
            items.append(replace(word[0],text=symbol,right=word[-1].right))
    for op in [g for g in items if g.text in _OPERATORS]:
        if abs(op.y-y) > .55*size:
            raise Uncertain("operator_baseline")
        taken, text = _limits(items, op, y, size)
        items = [g for g in items if g not in taken and g != op]
        items.append(replace(op, text=text, y=y, size=size,
                             right=max([op.right, *(g.right for g in taken)])))
    for accent in [g for g in items if g.text == "~"]:
        bases = [g for g in items if g.text.isalpha() and abs(g.x-accent.x) < size*.30
                 and .2*size < g.y-accent.y < .85*size]
        if len(bases)!=1:
            raise Uncertain("accent")
        items = [g for g in items if g not in (*bases,accent)]
        items.append(replace(bases[0], text="\\tilde{"+bases[0].text+"}"))
    base = sorted((g for g in items if abs(g.y-y) <= size*.075 and g.size >= size*.76),
                  key=lambda g:g.left)
    if not base:
        raise Uncertain("no_base")
    scripts = [[[], []] for _ in base]
    for g in items:
        if g in base:
            continue
        if not (.24*size <= g.size <= .80*size and .065*size <= abs(g.y-y) <= 1.25*size):
            raise Uncertain("multiple_baselines")
        i = next((i for i in reversed(range(len(base))) if base[i].x < g.x), None)
        if i is None or base[i].text in "=+−(⟨[/," or base[i].text.startswith(("∫", "∑")):
            raise Uncertain("orphan_script")
        scripts[i][int(g.y < y)].append(g)
    out = []
    edge = None
    for g, pair in zip(base,scripts):
        if edge is not None and g.left-edge > size*1.05:
            raise Uncertain("column_gap")
        text = g.text
        if "bold" in g.face and text.isalpha():
            text = "\\mathbf{"+text+"}"
        edge = g.right
        for mark, group in zip("_^", pair):
            if group:
                if min(t.left for t in group)-g.right > .50*size:
                    raise Uncertain("script_gap")
                edge = max(edge, max(t.right for t in group))
                text += mark + "{" + _compose(group, [], depth=depth+1) + "}"
        out.append(text)
    return _validate("".join(out))


def _recover(chars, lines, curves=(), page=None):
    # Tiny rounding errors in legacy transforms can set pdfplumber's upright
    # flag to False. Allow horizontal italic shear, but not rotated baselines.
    if len(chars)>180 or any(a<=0 or d<=0 or abs(b)>.01*a or abs(c)>.50*d
                             for a,b,c,d,*_ in (char["matrix"] for char in chars)):
        raise Uncertain("complex_layout")
    items = [_glyph(c) for c in chars]
    ref = max((g for g in items if g.text in _RELATIONS), key=lambda g:g.size)
    if ref.size < 4 or max(g.size for g in items if g.text not in _OPERATORS) > ref.size*1.24:
        raise Uncertain("small_relation")
    left, top, right, bottom = _bounds(chars)
    if "cambriamath" in ref.face:
        if sum(g.text in ("σ","\u0dcd") for g in items)>6:
            raise Uncertain("complex_layout")
        for i, (glyph,c) in enumerate(zip(items, chars)):
            if glyph.text in ("σ","\u0dcd") and page is not None and _is_sum(page,c):
                items[i] = replace(glyph,text="∑")
        items.extend(list(_cambria_brackets(curves,(left,top,right,bottom),items)))
    if any(len(g.text)!=1 or not re.fullmatch(
            r"[A-Za-z0-9α-ωΑ-Ωℓ≤≥≠≈=∙⋅×∑∫∞→∀∂∈+−\-*/|:;,.(){}\[\]~]",g.text) for g in items):
        raise Uncertain("unsupported_glyph")
    bars, vertical = [], []
    margin = ref.size*.85 if "cambriamath" in ref.face else 4
    for line in lines:
        x, u = line["x0"], line["x1"]
        v = (line["top"]+line["bottom"])/2
        if not (left-margin <= x and u <= right+margin and top < v < bottom):
            continue
        if u-x >= ref.size*.25 and line["height"] < 1.4:
            bars.append((x, v, u))
        elif u-x < 1.4 and line["height"] > .8*ref.size:
            vertical.append((x, v, line["height"]))
        elif line["height"] > .45*ref.size and line.get("object_type") != "rect":
            raise Uncertain("unresolved_vector")
    if vertical:
        if len(vertical)!=2:
            raise Uncertain("unresolved_vector")
        (x1,y1,h1),(x2,y2,h2) = sorted(vertical)
        if (abs(h1-h2)>1 or abs(y1-y2)>1 or abs(y1-ref.y+.25*ref.size)>.12*ref.size
                or x2-x1 < ref.size or not any(x1 < g.x < x2 for g in items)):
            raise Uncertain("unresolved_vector")
        items.extend(Glyph("|", x, x, ref.y, ref.size) for x in (x1,x2))
    if len(bars)>8:
        raise Uncertain("complex_grid")
    text = _compose(items, bars, (ref.y, ref.size)).rstrip(".,")
    # A function name can be in the neighbouring prose font, outside the run.
    if text.startswith("(") and ")=" in text:
        raise Uncertain("possible_missing_name")
    if not _features(text) and not ("cambriamath" in ref.face and "[" in text and text.count("=")>=2):
        raise Uncertain("plain_relation")
    if len(text)>340:
        raise Uncertain("complex_layout")
    return text


def formula_regions(page, chars):
    result = []
    for run in _candidates(chars):
        if len(run)<4 or not any(c["text"] in _RELATIONS for c in run):
            continue
        if not any("symbol" in c["fontname"].lower() or "math" in c["fontname"].lower()
                   for c in run):
            continue
        if len(result)>=50:
            break
        reason = ""
        try:
            last = max(run,key=lambda c:c["x1"])
            if last["text"]=="=" and "cambriamath" in last["fontname"].lower():
                # Some slide editors finish an equation with a prose-font number.
                end = last["x1"]
                tail = []
                for c in sorted(chars,key=lambda c:c["x0"]):
                    if c["x0"] < last["x1"]-.2 or abs(c["matrix"][5]-last["matrix"][5])>1:
                        continue
                    if c["x0"]-end>last["size"]*.32 or not re.fullmatch(r"[0-9.]",c["text"]):
                        break
                    tail.append(c)
                    end = c["x1"]
                if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?","".join(c["text"] for c in tail)):
                    run = run+tail
            formula = _recover(run, page.lines+page.rects, page.curves, page)
        except Uncertain as exc:
            reason = str(exc)
            if reason=="plain_relation":
                continue
            formula = ""
        result.append(MathRegion("math" if formula else "math_review", _bounds(run),
                                 formula, "pdf-geometry", None, reason, len(run), _features(formula)))
    return sorted(result,key=lambda r: (r.bbox[1],r.bbox[0]))
