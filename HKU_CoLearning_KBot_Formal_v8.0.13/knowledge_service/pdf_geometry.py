"""Conservative, local second pass for printed mathematics.

Reconstruct only simple layouts. A failed match never authorizes an edit.
No OCR, model calls, course-specific constants or algebraic simplification.
"""
from __future__ import annotations

import re
import unicodedata
from statistics import median

from .pdf_crop import _inside
from .pdf_math import _glyph, _balanced


def _text(s):
    return unicodedata.normalize("NFKC", s).translate(str.maketrans("−–ϕϵϑϱ", "--φεθρ"))


# No general TeX expansion. Only recognize non-nested, rectangular tables of scalars.
_MATRIX = re.compile(r"\\begin\{(bmatrix|array)\}(?:\{([clr]+)\})?([^{}]{1,600}?)\\end\{\1\}")
_SCALAR = re.compile(r"(?:[+\-]?(?:\d+(?:\.\d+)?|[A-Za-zα-ωΑ-Ω]))")


def _matrix(m):
    env, cols, body = m.groups()
    rows = [row.split("&") for row in body.split(r"\\")]
    width = len(rows[0])
    if ((env == "array" and len(cols or "") != width) or (env == "bmatrix" and cols)
            or not 2 <= len(rows) <= 8 or not 1 <= width <= 8
            or any(len(row) != width or not all(_SCALAR.fullmatch(c) for c in row) for row in rows)):
        raise ValueError("Unsupported matrix")
    content = ";".join("&".join(row) for row in rows)
    return "[" + content + "]" if env == "bmatrix" else content


def _canonical(value, printed):
    if not _balanced(value) or not value.isprintable():
        return None
    # Tokenize commands before deleting spaces so that e.g. '\lambda x' stays two symbols.
    def replace(m):
        k = m[1]
        if k in {"begin", "end"}:
            return m[0]
        if k in {"left", "right"}:
            return ""
        if k in {"frac", "dfrac", "tfrac"}:
            return "÷F"
        if k in printed and len(printed[k]) == 1:
            return printed[k]
        raise ValueError("Unknown command")
    value = re.sub(r"(?<!\\)\\([a-zA-Z]+)", replace, _text(value)).replace(" ", "")
    if not re.fullmatch(r"[a-zA-Zα-ωΑ-Ω0-9\\{}=+\-*/^_.,()\[\]√±×·&÷]+", value):
        return None
    value = _MATRIX.sub(_matrix, value)
    if "\\" in value:
        return None
    return re.sub(r"([_^])\{([a-zA-Zα-ωΑ-Ω0-9]+)\}",
                  lambda m: "".join(m[1]+s for s in m[2]), value)


def _mark(o):
    """Return a vector bracket or a radical with a horizontal roof and a left hook."""
    if not o.get("fill") or o["height"] < 3:
        return ""
    path = "".join(p[0] for p in o.get("path", ()))
    x, u, y, h = o["x0"], o["x1"], o["top"], o["height"]
    pts = o.get("pts", [])
    if .09*h < u-x < .4*h and pts:
        if path in ("mlcccclcccch", "mcccclcccch"):
            return "(" if pts[0][0] > (x+u)/2 else ")"
        if path == "mlllllllh":
            stem = [a for (a,b),(c,d) in zip(pts,pts[1:]) if abs(a-c)<.05 and abs(b-d)>.98*h]
            if len(stem)==1:
                return "[" if stem[0] < (x+u)/2 else "]"
    if not (u-x > h and len(pts) >= 9 and re.fullmatch("ml+h", path)):
        return ""
    roof = [a for a,b in pts if abs(b-y) < .12*h]
    foot = [a for a,b in pts if b-y > .9*h]
    if (roof and foot and max(roof) >= u-.05*h and min(roof) > min(foot) + .12*h
            and .12*h < min(foot)-x < .65*h and min(roof)-x < 1.05*h
            and any(a-x < .1*h and .3*h < b-y < .85*h for a,b in pts)):
        return "√"
    return ""


def _row(glyphs, marks, em):
    base = [g.y for g in glyphs if g.size > .88*em]
    if not base or max(base)-min(base) > .18*em:
        raise ValueError("Multiple baselines")
    baseline = median(base)
    tokens = []
    for g in glyphs:
        s = _text(g.text)
        if not re.fullmatch(r"[a-zA-Zα-ωΑ-Ω0-9=+\-*/.,()\[\]√±×·]", s):
            raise ValueError("Unverified character")
        if g.size <= .88*em:
            if abs(g.y-baseline)<.12*em or not s.isalnum():
                raise ValueError("Unverified script")
            s = ("^" if g.y < baseline else "_") + s
        tokens.append((g.x, s))
    for o,mark in marks:
        if not o["top"]-.1*em < baseline < o["bottom"]+.15*em:
            raise ValueError("Misaligned mark")
        if mark=="√":
            if not any(o["x0"] < g.x < o["x1"] for g in glyphs):
                raise ValueError("Empty radical")
            tokens.extend([(o["x0"],"√{"),(o["x1"],"}")])
        else:
            tokens.append(((o["x0"]+o["x1"])/2,mark))
    return "".join(c for _,c in sorted(tokens))


def _cells(items, em):
    rows = []
    for glyph in sorted(items,key=lambda g:g.y):
        if not rows or glyph.y - rows[-1][0].y > .15*em:
            rows.append([])
        rows[-1].append(glyph)
    if len(rows)<2:
        raise ValueError("Missing rows")
    result = []
    for row in rows:
        prev = None
        cells = [""]
        for g in sorted(row,key=lambda g:g.left):
            if prev and g.left-prev.right > .55*em:
                cells.append("")
            cells[-1] += _text(g.text)
            prev = g
        if not all(_SCALAR.fullmatch(c) for c in cells):
            raise ValueError("Unverified cell")
        result.append("&".join(cells))
    return "["+";".join(result)+"]"


def _matrices(gs, marks, em):
    parts = []
    boundaries = sorted((o["x0"],o["x1"],s) for o,s in marks
                        if s in "[]" and o["height"]>1.4*em)
    if len(boundaries)%2:
        raise ValueError("Unpaired matrix")
    for (a,b,left),(c,d,right) in zip(boundaries[::2],boundaries[1::2]):
        if left+right!="[]":
            raise ValueError("Nested matrix")
        before = [g for g in gs if g.x<a]
        if before:
            parts.append(_row(before,[(o,s) for o,s in marks if o["x1"]<a],em))
        parts.append(_cells([g for g in gs if b<g.x<c], em))
        if any(a<=g.x<=b or c<=g.x<=d for g in gs) or any(b<o["x0"]<c for o,_ in marks):
            raise ValueError("Unsupported matrix layout")
        gs = [g for g in gs if g.x>d]
        marks = [(o,s) for o,s in marks if o["x0"]>d]
    if gs or marks:
        parts.append(_row(gs,marks,em))
    return "".join(parts)


def _fraction(gs, marks, bar, em):
    mid = (bar["top"]+bar["bottom"])/2
    def band(x,y):
        if bar["x0"]-.4<=x<=bar["x1"]+.4 and abs(y-mid)<1.62*em:
            return "num" if y<mid else "den"
        return "before" if x < bar["x0"] and y<mid+1.62*em else "after"
    def render(side):
        chars = [g for g in gs if band(g.x,g.y)==side]
        symbols = [(o,s) for o,s in marks if band((o["x0"]+o["x1"])/2,(o["top"]+o["bottom"])/2)==side]
        if not chars and not symbols and side in ("before","after"):
            return ""
        return _row(chars,symbols,em)
    return render("before")+"÷F{"+render("num")+"}{"+render("den")+"}"+render("after")


def match(page, box, value, printed):
    """Require a complete ordered match, including signs, decimal precision and script roles."""
    expected = _canonical(value,printed)
    if not expected or not re.search(r"[a-zA-Zα-ωΑ-Ω0-9]",expected):
        return None
    gs = [_glyph(c) for c in page.chars if c["text"].strip() and _inside(c,box)]
    if not gs:
        return None
    em = max(g.size for g in gs)
    marks = [(o,m) for o in page.curves if _inside(o,box) and (m:=_mark(o))]
    bars = [o for o in page.lines+page.rects+page.curves
            if o["height"]<.14*em and o["width"]>.6*em and _inside(o,box)]
    if len(bars)>1:
        return None
    if bars:
        actual = _fraction(gs,marks,bars[0],em)
    else:
        actual = _matrices(gs,marks,em)
    if actual == expected:
        return value
    # A single initial alignment equals may be missing from the transcription.
    # Restore only the exact glyph read from the PDF, never infer an operand.
    if not expected.startswith("=") and actual=="="+expected:
        return "= "+value
    return None
