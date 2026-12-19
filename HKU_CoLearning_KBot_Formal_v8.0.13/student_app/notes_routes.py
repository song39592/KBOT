"""Match evidence to subquestions for Notes V8 and V9 without consulting labels."""
import re
from time import perf_counter

from common.notes_engine import apply_evidence_policy, references_from_chunks
from common.notes_evidence import defined_terms, words, select_passages, missing_compounds
from common.quiz_parser import clean_text
from student_app.notes_pairs import Segment, comparison_pair, example_index, example_numbers, split_comparison
from student_app.notes_pages import review


def independent_parts(question):
    """Preserve shared context, e.g. 'loss and risk in a Bayes classifier'."""
    body = question.strip().rstrip("?.")
    match = re.search(r"\b(?:differences?\s+between\s+(.+?)\s+and\s+|"
                      r"how\s+does\s+(.+?)\s+compare\s+(?:with|to)\s+)"
                      r"(.+?)(\s+(?:in|for|under)\s+.+)?$", body, re.I)
    if match:
        first, second = match[1] or match[2], match[3]
        return tuple(t + (match[4] or "") for t in (first, second))
    if pair := split_comparison(question):
        return pair
    parts = re.split(r",?\s+and\s+(?=(?:how|why|which|what|where|identify|explain|separately)\b)",
                     body, maxsplit=1, flags=re.I)
    if len(parts) == 2 and all(len(words(p)) >= 2 for p in parts):
        return tuple(parts)
    return None


def _chunk(row):
    return dict(chunk_id=row["id"], document_id=row["document_id"], chapter_id=row["chapter_id"],
                chapter=row["chapter_label"], section=row["section_label"], page=row["page"],
                text=row["text"], source_file=row["source_file"], knowledge_key=row["knowledge_key"])


def _numbered(client, numbers):
    rows = {r["id"]: r for r in client.chapter_rows}
    index = example_index(Segment(r["page"], r["text"], key=r["id"]) for r in rows.values())
    routes, pair, chunks = [], [], []
    for n in numbers:
        segment = index.get(n)
        route = dict(query="Example " + n, kind="Heading + answer", pages=[])
        if segment:
            row = rows[segment.key]
            chunk = _chunk(row)
            excerpt = references_from_chunks([chunk])[0]["excerpt"]
            answer = clean_text(segment.text)
            if answer in excerpt:
                chunks.append(chunk)
                pair.append(Segment(row["page"], answer, key=row["id"]))
                route.update(pages=[row["page"]], evidence=answer)
        routes.append(route)
    if len({p.page for p in pair}) != len(numbers):
        pair = []
    return routes, pair, chunks


def _shared_example(client, number, parts, branches):
    """A numbered example can have its heading and answer in separate chunks.
    Require an independently retrieved answer and evidence for both subquestions.
    """
    _, answers, _ = _numbered(client, [number])
    if not answers or answers[0].key not in {c["chunk_id"] for c in branches}:
        return []
    text = answers[0].text
    terms = set(words(text))
    needs = [set(words(p)) - {"example"} for p in parts]
    for i, part in enumerate(parts):
        symbols = set(re.findall(r"\b[b-z]\b", part))
        if symbols and not symbols <= set(re.findall(r"\b[b-z]\b", text)):
            return []
        if not symbols and not (needs[i] - needs[1-i]) & terms:
            return []
        if not set(re.findall(r"\b[A-Z]{2,}\b", part)) <= set(re.findall(r"\b[A-Z]{2,}\b", text)):
            return []
    return answers * 2


def _existing(trace, parts, cited, encoder):
    chunks = trace["search"]["results"]
    segments = []
    for d in trace.get("decisions", []):
        if d["kept"] or d["reason"] in {"Insufficient coverage gain", "Three passages selected"}:
            c = chunks[d["ref"] - 1]
            segments.append(Segment(c["page"], d["text"], d["ref"], c["section"], c["chunk_id"]))
    pair = comparison_pair(parts, segments, cited[0], encoder) if len(cited) == 1 else []
    routes = [dict(kind="Existing passages", query=q, pages=[s.page for s in segments],
                   evidence=pair[i].text if pair else "") for i, q in enumerate(parts)]
    return routes, pair


def _explicit_definition(text, distinct):
    """Distinguish a descriptive definition from a formula, heading or conditional example."""
    patterns = (
        r"\b([\w -]{1,55}?)\s+(?:states|means|is defined as|refers to|represents)\b",
        r"\b(?:is|are)\s+(?:called\s+|the\s+|an?\s+)([\w -]{1,48})(?=[.!?•◼]|$)",
        r"\b([\w -]{1,55}?)\s+(?:is|are)\s+(?:an?|the)\s+",
    )
    return any(distinct <= set(words(m[1])) for pattern in patterns
               for m in re.finditer(pattern, text, re.I))


def _definition(query, distinct, decisions, branch):
    """Only accept a unique definitional passage for this side of a concept pair."""
    options = []
    for d in decisions["decisions"]:
        if (d["initial_gate"] != "Eligible" or d["passage_cosine"] < 0.50
                or not distinct or not distinct <= defined_terms(d["text"])
                or not _explicit_definition(d["text"], distinct)):
            continue
        if not set(re.findall(r"\b[A-Z]{2,}\b", query)) <= set(re.findall(r"\b[A-Z]{2,}\b", d["text"])):
            continue
        c = branch[d["ref"] - 1]
        options.append(Segment(c["page"], d["text"], d["ref"], c["section"], c["chunk_id"]))
    return options[0] if len(options) == 1 else None


def _independent(client, chapter, parts, prefer_definitions):
    """Two independent V5-D rankings and V6-B selections. Retain a witness for each side."""
    routes, pair, chunks = [], [], []
    definitions = []
    terms = [set(words(part)) for part in parts]
    for i, query in enumerate(parts):
        start = perf_counter()
        branch = client.search(query, chapter, 8, {})["results"]
        elapsed = (perf_counter() - start) * 1000
        chunks.extend(branch)
        refs = references_from_chunks(branch)
        decisions = {}
        choices = select_passages(query, refs, decisions, reranker=client.reranker)
        route = dict(kind="Independent BM25 + BGE", query=query, pages=[c["page"] for c in branch],
                     search_ms=round(elapsed, 3), scoring_ms=client.reranker.elapsed)
        distinct = terms[i] - terms[1-i]
        if prefer_definitions:
            definition = _definition(query, distinct, decisions, branch)
            if definition:
                definitions.append(definition)
        required = set(re.findall(r"\b[A-Z]{2,}\b", query))
        for p in choices:
            c = branch[p.ref - 1]
            hits = set(words(p.text.removeprefix(c["section"])))
            cosine = next(d["passage_cosine"] for d in decisions["decisions"]
                          if d["ref"] == p.ref and d["text"] == p.text)
            if (not distinct.intersection(hits) or cosine < 0.60 or missing_compounds(query, [p])
                    or not required <= set(re.findall(r"\b[A-Z]{2,}\b", p.text))):
                continue
            route.update(evidence=p.text, match=c["page"], cosine=cosine)
            pair.append(Segment(c["page"], p.text, p.ref, c["section"], c["chunk_id"]))
            break
        routes.append(route)
    if len(definitions) == 2:
        for route in routes:
            route["anchor"] = "Explicit definition"
        pair = definitions
    return routes, pair if len(pair) == 2 else [], chunks


def _merge(search, extra):
    """Stable union. Existing reference IDs never move."""
    seen = {c["chunk_id"] for c in search["results"]}
    listed = {c["chunk_id"] for c in search["pool"]}
    for c in extra:
        key = c["chunk_id"]
        if key not in seen:
            seen.add(key)
            search["results"].append(c)
        if key not in listed:
            listed.add(key)
            search["pool"].append(dict(chunk_id=key, page=c["page"], relevance=c.get("relevance")))
    search["candidate_count"] = len(search["pool"])


def _answer(trace, pair, result, *, review_pages=False):
    refs = references_from_chunks(trace["search"]["results"])
    sources = {r["chunk_id"]: r for r in refs}
    if not all(p.key in sources and p.text in sources[p.key]["excerpt"] for p in pair):
        return None
    # Replacing a worked example's question block with its answer block can
    # silently remove instructions on the same page. Preserve complementary text.
    selected = list(dict.fromkeys(pair))
    for item in trace.get("sentences", []):
        original = refs[item["ref"] - 1]
        if (len(selected) < 3 and original["page"] in {p.page for p in pair}
                and all(original["chunk_id"] != p.key for p in selected)
                and not any(item["text"] in p.text or p.text in item["text"] for p in selected)
                and item["text"] in original["excerpt"]):
            selected.append(Segment(original["page"], item["text"], key=original["chunk_id"]))
    for d in trace.get("decisions", []):
        if d["kept"]:
            d.update(kept=False, order=None, reason="Superseded by page review" if review_pages else "Superseded by paired evidence")
    sections, sentences = [], []
    for p in selected:
        ref = sources[p.key]["reference_id"]
        if any(s["text"] == p.text and s["ref"] == ref for s in sentences):
            continue
        sections.append(dict(kind="course", text=p.text, reference_ids=[ref]))
        sentences.append(dict(ref=ref, text=p.text, score=None))
        trace["decisions"].append(dict(ref=ref, text=p.text, score=None, kept=True,
                                       order=len(sections), reason="Selected by page review" if review_pages else "Selected for subquestion"))
    trace.update(sentences=sentences, method=trace["method"] + (" / Page review" if review_pages else " / Paired evidence"))
    updated = apply_evidence_policy(dict(sections=sections, evidence_status="partial"))
    updated.update(citations=[r for r in refs if r["reference_id"] in updated["used_reference_ids"]],
                   answering_source=result["answering_source"])
    return updated


def _review_pages(client, question, result, trace):
    audit = trace["routes"]
    before = list(dict.fromkeys(c["page"] for c in result["citations"]))
    audit["before_review"] = before
    choice = review(question, client.chapter_rows, trace)
    if not choice:
        return result
    reason, evidence = choice
    keys = {s.key for s in evidence}
    _merge(trace["search"], [_chunk(r) for r in client.chapter_rows if r["id"] in keys])
    updated = _answer(trace, evidence, result, review_pages=True)
    if not updated:
        return result
    for step in audit["steps"]:
        if "selected" in step:
            step.setdefault("match", step.pop("selected"))
    for s in evidence:
        audit["steps"].append(dict(kind="Page review", query=question, pages=[s.page],
                                   selected=s.page, evidence=s.text, anchor=reason))
    audit.update(applied=True, reason=reason, retained_context=len(trace["sentences"]) - len(evidence))
    return updated


def _joint_review(client, question, topic, result, trace):
    from student_app.notes_grounding import check_specifics, choose_pages
    search, route = trace["search"], trace["routes"]
    current = list(dict.fromkeys(r["page"] for r in result["citations"]))
    extra = route["joint"] = dict(before=current, prior_reason=route["reason"])
    initial = [c["page"] for c in search["results"]] + [c["page"] for c in search["pool"][:9]]
    choice = check_specifics(client.chapter_rows, question, current, route)
    if not choice:
        choice = choose_pages(client.encoder, client.chapter_rows, question, topic, current,
                              initial, route["applied"], extra)
    else:
        extra["specific"] = choice[0]
    return _apply_page_choice(client, question, result, trace, choice, "PDF page context")


def _apply_page_choice(client, question, result, trace, choice, stage):
    if not choice:
        return result
    search, route = trace["search"], trace["routes"]
    reason, evidence = choice
    keys = {s.key for s in evidence}
    _merge(search, [_chunk(r) for r in client.chapter_rows if r["id"] in keys])
    updated = _answer(trace, evidence, result, review_pages=True)
    if not updated:
        return result
    for step in route["steps"]:
        if "selected" in step:
            step.setdefault("match", step.pop("selected"))
    for s in evidence:
        route["steps"].append(dict(kind=stage, query=question, pages=[s.page],
                                   selected=s.page, evidence=s.text, anchor=reason))
    route.update(applied=True, reason=reason, retained_context=len(trace["sentences"]) - len(evidence))
    return updated


def decompose(client, chapter, result, trace, *, topic=""):
    search = trace["search"]
    question = search["topic_audit"]["effective"]
    cited = list(dict.fromkeys(c["page"] for c in result["citations"]))
    audit = trace["routes"] = dict(original=cited, initial_k=len(search["results"]),
                                   steps=[], applied=False, reason="No supported split")
    if result["evidence_status"] == "clarify":
        audit["reason"] = "Preserved clarification"
        return result
    start = perf_counter()
    base_ms = client.reranker.elapsed
    steps = audit["steps"]
    pair, extra = [], []
    if numbers := example_numbers(question):
        if client.strategy != "V8-B":
            routes, pair, extra = _numbered(client, numbers)
            steps.extend(routes)
            audit["reason"] = "Missing or ambiguous example answer"
    elif client.strategy != "V8-A":
        parts = split_comparison(question)
        if parts:
            routes, pair = _existing(trace, parts, cited, client.encoder)
            steps.extend(routes)
            audit["reason"] = "No reliable complementary pair"
        if client.strategy in ("V8-D", "V8-E", "V9", "V10", "V11") and not pair and (parts := independent_parts(question)):
            # Never infer the identity of a worked example from proximity alone.
            ids = set(re.findall(r"\bexample\s+(\d+(?:\.\d+)+)", question, re.I))
            use_defs = client.strategy in ("V8-E", "V9", "V10", "V11") and not ids and bool(
                re.search(r"\b(?:compare|contrast|differences?\s+between)\b", question, re.I))
            routes, pair, extra = _independent(client, chapter, parts, use_defs)
            steps.extend(routes)
            audit["reason"] = "Insufficient independent evidence"
            if ids:
                pair = _shared_example(client, next(iter(ids)), parts, extra) if len(ids) == 1 else []
                audit["reason"] = "Example identity unconfirmed"
                if pair:
                    for route in routes:
                        route["anchor"] = "Example " + next(iter(ids))
            elif pair and cited and not routes[0].get("anchor") and not set(cited) <= {p.page for p in pair}:
                pair = []
                audit["reason"] = "Would discard an original citation"
    _merge(search, extra)
    if pair:
        updated = _answer(trace, pair, result)
        if updated:
            result = updated
            audit["retained_context"] = len(trace["sentences"]) - len(set(pair))
            anchor = steps[-1].get("anchor")
            reason = "Shared example answer" if anchor else "Paired source passages"
            audit.update(applied=True, reason="Paired definitions" if anchor == "Explicit definition" else reason)
            for step, p in zip(steps[-2:], pair, strict=True):
                step.update(selected=p.page, evidence=p.text)
        else:
            audit["reason"] = "Excerpt alignment failed"
    if client.strategy in ("V9", "V10", "V11"):
        result = _review_pages(client, question, result, trace)
    if client.strategy in ("V10", "V11"):
        result = _joint_review(client, question, topic, result, trace)
    if client.strategy == "V11":
        from student_app.notes_v11 import review as review_evidence
        current = list(dict.fromkeys(c["page"] for c in result["citations"]))
        event = audit["v11"] = dict(prior_reason=audit["reason"], before=current)
        choice = review_evidence(client.encoder, client.chapter_rows, question, topic, current, audit, event)
        updated = _apply_page_choice(client, question, result, trace, choice, "V11 evidence review")
        event["applied"] = updated is not result
        result = updated
    client.reranker.elapsed = base_ms + sum(r.get("scoring_ms", 0) for r in steps)
    audit["elapsed_ms"] = round((perf_counter()-start)*1000, 2)
    extra_search = sum(r.get("search_ms", 0) for r in steps)
    trace["retrieval_ms"] = round(trace["retrieval_ms"] + extra_search, 2)
    trace["answer_ms"] = round(trace["answer_ms"] + audit["elapsed_ms"] - extra_search, 2)
    return result
