"""V2.5.1. Plan, verify and classify PDF fallback. Only send pixels and layout."""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from dataclasses import asdict, replace
from io import BytesIO

from . import pdf_geometry, pdf_review as pr
from .pdf_coze import validate_answer, _valid
from .pdf_crop import _inside
from .pdf_image_filter import ImageIndex
from .pdf_math import _glyph, _balanced
from .pdf_numeric import _canonical
from .pdf_transcription import check_formula


def diagnostics(pages):
    """Review equations, numeric conflicts and image lines with anchored gaps."""
    checks = {}
    targets = pr.review_targets(pages)
    for page in pages:
        for r in page.pdf_regions:
            if r.kind == "ocr_check":
                checks[page.page, tuple(r.bbox), r.role] = [r.tesseract, r.rapid]
            elif (r.kind == "ocr" and 1 <= r.text.count("[…]") <= 3 and len(r.text) <= 500
                  and len(re.findall(r"[A-Za-z]{3,}", r.text)) >= 3
                  and not r.text.startswith("[…]") and not r.text.endswith("[…]")):
                targets.append(pr.Target(page.page, tuple(r.bbox), "text", "ocr_gap"))
                checks[page.page, tuple(r.bbox), "text"] = [r.text]
    seen, result = set(), []
    for t in sorted(targets, key=lambda x: (x.page, x.bbox[1], x.bbox[0])):
        key = (t.page, tuple(t.bbox), t.kind)
        if key not in seen:
            result.append(dict(**asdict(t), anchors=checks.get(key, []), state="queued"))
            seen.add(key)
    return result


def _inspect(data, items):
    # A single invalid box must not discard the entire document.
    try:
        pairs = list(pr.inspect_crops(data, [t for _, t in items]))
    except (ValueError, OSError, ArithmeticError):
        if len(items) == 1:
            yield items[0], None
        else:
            mid = len(items)//2
            yield from _inspect(data, items[:mid])
            yield from _inspect(data, items[mid:])
        return
    yield from zip(items, pairs, strict=True)


def _group(entries):
    dims = {i: im.size for i, (_, im, _) in entries.items()}
    caps = {i: pr.capacity(im.size, info.complexity) for i, (_, im, info) in entries.items()}
    for ids, layout in pr.suggest_groups(dims, limits=caps):
        targets, images, infos = zip(*(entries[i] for i in ids))
        try:
            stitched = pr._stitch(images, layout)
            b = pr._batch(targets, layout.name, [stitched], tuple(im.size for im in images))
        except ValueError:
            yield ids, None
            continue
        yield ids, replace(b, crop_info=infos)


def plan(data, regions):
    items = [(i, pr.Target(r["page"], tuple(r["bbox"]), r["kind"], r["reason"]))
             for i, r in enumerate(regions)]
    images = ImageIndex()
    entries, pixels = {}, 0
    for start in range(0, len(items), 16):
        for (i, target), pair in _inspect(data, items[start:start+16]):
            r = regions[i]
            if pair is None:
                r.update(state="filtered", detail="invalid_or_blank")
                continue
            im, info = pair
            r.update(size=list(im.size), crop=list(info.bbox))
            if info.warnings:
                r.update(state="filtered", detail=", ".join(info.warnings))
                continue
            alias, _ = images.add(i, target.kind, im, trim_white=True)
            if alias is not None:
                r.update(alias=alias)
                continue
            entries[i] = target, im, info
            pixels += im.width*im.height
            if pixels >= 16_000_000:
                yield from _group(entries)
                entries.clear()
                pixels = 0
    if entries:
        yield from _group(entries)


_GREEK = dict(zip("alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega".split(),
                  "αβγδεζηθικλμνξοπρστυφχψω"))
_GREEK.update({k.capitalize(): v.upper() for k, v in list(_GREEK.items())})
_GREEK.update(varepsilon="ε", varphi="φ", vartheta="θ", varrho="ρ", varpi="π")
_FUNCTIONS = set("exp log ln sin cos tan lim max min".split())
_MACROS = set(("frac tfrac dfrac sqrt sum prod int iint inf sup hat widehat bar overline tilde vec dot ddot left right "
               "big Big bigg Bigg cdot times div pm mp le ge leq geq approx neq ne infty partial nabla to rightarrow "
               "ldots cdots dots mathbb mathbf mathcal mathrm mathit operatorname boldsymbol quad qquad langle rangle "
               "mid vert Vert lvert rvert in notin sim propto forall exists").split())
_EQUIV = str.maketrans("−–ϕϵϑϱ", "--φεθρ")


def _symbols(s):
    return unicodedata.normalize("NFKC", s).translate(_EQUIV)


_PRINTED = dict(_GREEK, **{k:k for k in _FUNCTIONS}, times="×", cdot="·", div="÷",
                pm="±", mp="∓", le="≤", leq="≤", ge="≥", geq="≥", approx="≈",
                neq="≠", ne="≠", sum="∑", int="∫", prod="∏", sqrt="√", infty="∞")


def _plain(s):
    return _symbols(re.sub(r"\\([A-Za-z]+)", lambda m: _PRINTED.get(m[1], ""), s))


def _significant(text):
    return re.sub(r"[^a-zA-Zα-ωΑ-Ω0-9.=+*/×·÷±∓≤≥≈≠∑∫∏√∞\-]", "", text)


def _fraction_rows(page, box, glyphs):
    """Compare each side of a printed fraction bar in reading order."""
    size = max(g.size for g in glyphs)
    bars = [o for o in page.rects + page.lines + page.curves
            if o["height"] < .14*size and o["width"] > .6*size and _inside(o, box)]
    ordered = sorted(glyphs, key=lambda g:g.left)
    for bar in sorted(bars, key=lambda b:b["x0"]):
        mid = (bar["top"] + bar["bottom"])/2
        within = [g for g in ordered if bar["x0"]-.4 <= g.x <= bar["x1"]+.4]
        pair = [_significant(_symbols("".join(g.text for g in within if (g.y < mid) == above)))
                for above in (True, False)]
        if all(pair):
            yield pair


def _formula(page, box, value):
    commands = set(re.findall(r"\\([A-Za-z]+)", value))
    if (commands - _MACROS - _FUNCTIONS - _GREEK.keys()
            or re.search(r"\\(?![a-zA-Z]|[,;:! {}|])|[%#&$<>~]|[^\x20-\x7e\u0370-\u03ff\u2200-\u22ff−]", value)
            or re.search(r"(?:[=+\-*/_^,]|\\(?:frac|[dt]frac|cdot|times|sqrt|hat|sum|int|left|right))\s*$", value)):
        return "unsafe_or_incomplete"
    plain = _plain(value)
    if not re.search(r"[A-Za-zα-ωΑ-Ω0-9]", plain) or re.search(r"[a-zA-Z]{6,}", plain):
        return "invalid_expression"
    stack = []
    for ch in plain:
        if ch in "({[":
            stack.append(ch)
        elif ch in ")}]" and (not stack or stack.pop() != dict(zip(")}]", "({["))[ch]):
            return "unbalanced_expression"
    if stack or re.search(r"[\^_]\s*(?:[\^_}]|\{\s*\})", value):
        return "unbalanced_expression"
    fractions = []
    for m in re.finditer(r"\\[dt]?frac\b", value):
        pair = []
        i = m.end()
        for _ in range(2):
            while i < len(value) and value[i].isspace():
                i += 1
            if i >= len(value) or value[i] != "{":
                return "fraction_arguments"
            depth, start = 1, i
            while depth and i+1 < len(value):
                i += 1
                depth += int(value[i] == "{") - int(value[i] == "}")
            if depth or not value[start+1:i].strip():
                return "fraction_arguments"
            pair.append(_significant(_plain(value[start+1:i])))
            i += 1
        fractions.append(pair)
    glyphs = [_glyph(c) for c in page.chars if c["text"].strip() and _inside(c, box)]
    if not glyphs or check_formula(glyphs, value):
        return "no_reliable_glyphs"
    native = _symbols("".join(g.text for g in glyphs))
    # PDF drawing order can group by font. Require identity and multiplicity
    # of digits, variables, relations and signs, plus order on plain rows.
    if Counter(_significant(native)) != Counter(_significant(plain)):
        return "glyph_mismatch"
    if fractions != list(_fraction_rows(page, box, glyphs)):
        return "fraction_mismatch"
    if ("^" in value or "_" in value) and max(g.y for g in glyphs)-min(g.y for g in glyphs) < .12*max(g.size for g in glyphs):
        return "unverified_script"
    if not commands.intersection({"frac", "dfrac", "tfrac", "sum", "int", "prod"}):
        by_x = sorted(glyphs, key=lambda g:g.left)
        ordered = _symbols("".join(g.text for g in by_x))
        if _significant(ordered) != _significant(plain):
            return "symbol_order"
        em = max(g.size for g in glyphs)
        baseline = next(g.y for g in glyphs if g.size==em)
        small = [g for g in by_x if g.size<.88*em and abs(g.y-baseline)>.12*em and g.text.isalnum()]
        if small:
            scripts = re.findall(r"([_^])\s*(?:\{([a-zA-Zα-ωΑ-Ω0-9]+)\}|([a-zA-Zα-ωΑ-Ω0-9]))",plain)
            expected = [(op,s) for op,group,one in scripts for s in (group or one)]
            observed = [("^" if g.y<baseline else "_",_symbols(g.text)) for g in small]
            if expected!=observed:
                return "script_conflict"
    return ""


def rejection(page, region, value):
    kind = region["kind"]
    if kind == "formula":
        return _formula(page, region["crop"], value)
    if kind in {"unit", "cell"}:
        local = {_canonical(a, kind) for a in region["anchors"]}
        if region["reason"] == "sum_mismatch" or _canonical(value, kind) not in local:
            return "numeric_conflict"
        return ""
    if not region["anchors"] or re.search(r"(?:https?://|www\.|[<>\\{}@]|ignore .*instructions|system prompt|[…])", value, re.I):
        return "unverified_text"
    anchors = region["anchors"][0].split("[…]")
    if not 2 <= len(anchors) <= 4:
        return "text_mismatch"
    pattern = r"(.{1,64})".join(re.escape(part) for part in anchors)
    match = re.fullmatch(pattern, value)
    if not match:
        return "text_mismatch"
    if any(re.search(r"[\d±+−\-]",gap) for gap in match.groups()):
        return "unverified_number"
    return ""


POLICY = "2.5.1"


def reviewable(value, kind):
    """Manual review may resolve a content disagreement, never override input safety."""
    if not isinstance(value, str) or not _valid(value, kind):
        return False
    if kind != "formula":
        return not re.search(r"(?:https?://|www\.|<(?!-)|[>@]|ignore .*instructions|system prompt|[…])", value, re.I)
    if (not _balanced(value) or re.search(r"[%#$<>~]|[=+\-*/_^,]\s*$", value)
            or re.search(r"\\(?:begin|end)(?!\{(?:array|[bpvV]?matrix)\})", value)):
        return False
    stripped = value.replace(r"\\", "")
    allowed = _MACROS | _FUNCTIONS | set(_GREEK) | {"begin","end","vdots","ddots","det","text"}
    return (not re.search(r"\\(?![a-zA-Z]|[,;:! {}|])", stripped)
            and not (set(re.findall(r"\\([a-zA-Z]+)", stripped))-allowed))


def _keep_original(r, detail):
    r.update(state="local_only", risk="unreadable", detail=detail)
    r.pop("value", None)
    r.pop("candidate", None)


def _validate(doc, r, value):
    """Only a strict first pass or an independent local match may add evidence."""
    for key in ("candidate","detail","check","initial_detail","value"):
        r.pop(key,None)
    try:
        page = doc.pages[r["page"]-1]
        reason = rejection(page, r, value)
        if not reason and r["kind"] in {"cell","unit"}:
            readings = {_canonical(a,r["kind"]) for a in r["anchors"]}
            if len(readings-{""}) > 1:
                reason = "numeric_conflict"
        if not reason and r["kind"]=="formula" and any(
                _inside(o,r["crop"]) and pdf_geometry._mark(o)=="√" for o in page.curves):
            reason = "verify_radical"
    except Exception:
        reason = "validation_failed"
    if not reason:
        r.update(state="validated", risk="low", check="direct", value=value)
        return
    r["initial_detail"] = reason
    if r["kind"]=="formula" and re.search(r"[=+\-*/_^,]\s*$", value):
        _keep_original(r, "truncated_expression")
        return
    verified = None
    try:
        if r["kind"]=="text" and reason=="text_mismatch":
            # Collapse repeated whitespace only; never delete a separator between digits.
            compact = " ".join(value.split())
            normalized = dict(r, anchors=[" ".join(s.split()) for s in r["anchors"]])
            if not rejection(page, normalized, compact):
                verified = compact
        elif r["kind"]=="formula" and reason in {
                "unsafe_or_incomplete","glyph_mismatch","symbol_order","fraction_mismatch","verify_radical"}:
            if reviewable(value,"formula") and (reason!="unsafe_or_incomplete" or r"\begin{" in value):
                verified = pdf_geometry.match(page, r["crop"], value, _PRINTED)
    except (ValueError, KeyError, TypeError, ArithmeticError, IndexError):
        # Unknown syntax and ambiguous layouts cannot be promoted.
        pass
    if verified and reviewable(verified,r["kind"]):
        r.update(state="validated", risk="medium", value=verified,
                 check="pdf_geometry" if r["kind"]=="formula" else "whitespace")
    else:
        r.update(state="held", risk="high", detail=reason, candidate=value)


def classify(doc, r, result):
    r.update(status=result["status"], policy=POLICY)
    if result["status"] in {"uncertain","unreadable"}:
        _keep_original(r, result["status"])
    else:
        _validate(doc, r, result["value"])


def enrich(data, report, send, checkpoint):
    """Checkpoint each completed batch including negative answers and usage."""
    import pdfplumber
    regions = report["regions"]
    stopped = False
    with pdfplumber.open(BytesIO(data)) as doc:
        for ids, batch in plan(data, regions):
            if not batch:
                for i in ids:
                    regions[i].update(state="filtered", detail="canvas_limit")
                continue
            if not any(regions[i]["state"] == "queued" for i in ids):
                continue
            if stopped:
                for i in ids:
                    if regions[i]["state"] == "queued":
                        regions[i].update(state="retry", detail="deferred_after_service_error")
                continue
            checkpoint()
            try:
                row = send(batch)
            except Exception as exc:
                row = dict(state="failed", stage="prepare", error=type(exc).__name__, usage={}, cached=False)
            label = len(report["batches"])+1
            attempt = dict(number=label, layout=batch.layout, ids=list(ids), pages=[regions[i]["page"] for i in ids],
                           cached=row["cached"], stage=row.get("stage"), usage=row.get("usage", {}),
                           receipt=row.get("receipt"), elapsed_ms=row.get("elapsed_ms", 0))
            report["batches"].append(attempt)
            if row["state"] == "review":
                try:
                    results = validate_answer(json.dumps({"items": row["items"]}), batch)
                except (ValueError, TypeError, KeyError):
                    row = dict(state="failed", stage="validate", error="invalid_response")
            if row["state"] != "review":
                attempt.update(error=row.get("error", "api_error"))
                stopped = row.get("stage") != "validate"
                for i in ids:
                    regions[i].update(state="retry", detail=attempt["error"], batch=label)
            else:
                for i, result in zip(ids, results, strict=True):
                    r = regions[i]
                    r.update(batch=label)
                    classify(doc, r, result)
            checkpoint()
        for r in regions:
            if "alias" not in r or r["state"] != "queued":
                continue
            source = regions[r["alias"]]
            for k in ("batch", "status"):
                if k in source:
                    r[k] = source[k]
            candidate = source.get("candidate") or source.get("value")
            if candidate and source["state"] in {"validated", "added", "existing", "held"} and source.get("status")=="ok":
                classify(doc, r, dict(status="ok", value=candidate))
            elif source["state"]=="local_only":
                r.update(policy=POLICY)
                _keep_original(r, source["detail"])
            else:
                r.update(state=source["state"], detail=source.get("detail", ""))


def recheck(data, job, cache):
    """Re-evaluate legacy holds only. Never contact Coze or consume a failed receipt."""
    import pdfplumber
    regions = job["regions"]
    results = {}
    with pdfplumber.open(BytesIO(data)) as pdf:
        for i,r in enumerate(regions):
            if r["state"]!="held" or r.get("policy")==POLICY:
                continue
            if r.get("status") in {"uncertain","unreadable"}:
                classify(pdf,r,dict(status=r["status"],value=""))
                continue
            try:
                n = r["batch"]
                batch = job["batches"][n-1]
                if n not in results:
                    digest = batch["receipt"]
                    if not re.fullmatch("[a-f0-9]{64}",digest):
                        raise ValueError("Invalid receipt path")
                    saved = json.loads((cache/(digest+".json")).read_text(encoding="utf8"))
                    if saved.get("state")!="review" or batch["stage"]!="complete":
                        raise ValueError("Unresolved receipt")
                    targets = tuple(pr.Target(regions[k]["page"],tuple(regions[k]["bbox"]),regions[k]["kind"])
                                    for k in batch["ids"])
                    spec = pr.Batch(targets,batch["layout"],(),())
                    answers = validate_answer(json.dumps({"items":saved["items"]}),spec)
                    results[n] = dict(zip(batch["ids"],answers,strict=True))
                answer = results[n][r.get("alias",i)]
                if answer["status"]!=r["status"]:
                    raise ValueError("Wrong receipt")
            except (KeyError,ValueError,TypeError,OSError,IndexError,AttributeError,RecursionError):
                r.update(risk="high", cache_missing=True)
                continue
            r.pop("cache_missing",None)
            classify(pdf,r,answer)
    job["policy"] = POLICY


def summary(report):
    regions = report["regions"]
    batches = report["batches"]
    counts = Counter(r["state"] for r in regions)
    live = [b for b in batches if not b["cached"] and b["stage"] in ("upload","chat","validate","complete")]
    chats = [b for b in live if b["stage"] != "upload"]
    attempted = [r for r in regions if r.get("batch") and "alias" not in r
                 and batches[r["batch"]-1]["stage"] in ("chat","complete","validate")]
    ok = sum(r.get("status") == "ok" for r in attempted)
    return dict(version=report.get("policy","2.5"), state=report["state"], regions=len(regions), queued=counts["queued"],
                local_only=counts["local_only"], rechecked=sum(r.get("check") in {"pdf_geometry","whitespace"} for r in regions),
                direct=sum(r["state"] in {"validated","added","existing"} and r.get("check","direct")=="direct" for r in regions),
                reviewed=sum("review" in r for r in regions),
                legacy_held=sum(r["state"]=="held" and r.get("policy")!=POLICY for r in regions),
                duplicates=sum("alias" in r for r in regions), filtered=counts["filtered"],
                recognized=ok, attempted=len(attempted), success_rate=round(100*ok/len(attempted),2) if attempted else None,
                validated=counts["validated"]+counts["added"]+counts["existing"], held=counts["held"],
                retry=counts["retry"], added=counts["added"], existing=counts["existing"],
                calls=len(chats), uploads=len(live), completed=sum(b["stage"] == "complete" for b in chats),
                cached=sum(b["cached"] for b in batches), layouts=dict(Counter(b["layout"] for b in batches)),
                tokens=sum(b["usage"].get("token_count",0) for b in chats),
                missing_usage=sum("token_count" not in b["usage"] for b in chats),
                input_tokens=sum(b["usage"].get("input_count",0) for b in chats),
                output_tokens=sum(b["usage"].get("output_count",0) for b in chats),
                error=report.get("error",""))
