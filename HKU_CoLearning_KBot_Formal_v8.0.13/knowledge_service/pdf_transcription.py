"""Offline cross-check of untrusted formula transcriptions. Never rewrite a result."""
from __future__ import annotations

from io import BytesIO
import re

from .pdf_crop import _inside
from .pdf_math import _glyph

_VARIANTS = {"theta":"θϑ", "phi":"φϕ", "pi":"πϖ", "epsilon":"εϵ", "rho":"ρϱ", "sigma":"σς"}
_FUNCTIONS = {"log", "ln", "sin", "cos", "tan", "lim", "min", "max", "exp", "sinh", "cosh"}
_CONFUSABLES = str.maketrans({"1":"l", "0":"o", "5":"s", "I":"l"})


def check_formula(glyphs, value):
    """Flag a possible normalization, not proof of an error. Ignore unanchored cases."""
    flags = []
    symbols = {g.text for g in glyphs}
    commands = set(re.findall(r"\\([A-Za-z]+)", value))
    for base, variants in _VARIANTS.items():
        if ({base, "var"+base} <= commands and len(symbols.intersection(variants)) == 1):
            flags.append(dict(reason="mixed_greek_forms", native=next(iter(symbols.intersection(variants))),
                              latex="\\"+base+" / \\var"+base))
    # Confusable glyphs inside a function name are evidence only on the same baseline.
    # Require a compact run followed by '(' so that 1 log(x) does not match 1og(x).
    ordered = sorted(glyphs, key=lambda g:g.left)
    for i,g in enumerate(ordered):
        if g.text not in ("1","0","5","I"):
            continue
        row = [a for a in ordered[max(0,i-6):i+7] if abs(a.y-g.y) <= .22*g.size]
        at = row.index(g)
        for op in sorted(_FUNCTIONS.intersection(commands)):
            for start in range(max(0,at-len(op)+1),at+1):
                seq = row[start:start+len(op)+1]
                if len(seq) != len(op)+1 or seq[-1].text != "(":
                    continue
                raw = "".join(a.text for a in seq[:-1])
                if (raw.translate(_CONFUSABLES) == op and raw != op
                        and all(-.25*g.size <= b.left-a.right <= .35*g.size
                                for a,b in zip(seq,seq[1:]))):
                    entry = dict(reason="ambiguous_function",native=raw,latex="\\"+op)
                    if entry not in flags:
                        flags.append(entry)
    return flags


def crosscheck(pdf, results):
    """Recompute from the current PDF even on cache hits. No PDF text goes into API receipts."""
    import pdfplumber
    with pdfplumber.open(BytesIO(pdf)) as doc:
        for row in results:
            if not row.get("items"):
                continue
            flags = {}
            for item,loc,info in zip(row["items"],row["source"]["local"],row["crop_info"],strict=True):
                if item["status"] != "ok" or loc["kind"] != "formula":
                    continue
                page = doc.pages[loc["page"]-1]
                glyphs = [_glyph(c) for c in page.chars if c["text"].strip() and _inside(c,info["bbox"])]
                checks = check_formula(glyphs,item["value"])
                if checks:
                    flags[item["id"]] = checks
            row["crosscheck"] = flags
