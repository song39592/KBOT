"""V4 topic assistance for Notes only. Question search remains the fallback."""
from __future__ import annotations

import math
import re

from common.knowledge_client import KnowledgeServiceError
from common.notes_evidence import named_terms, select_passages, strip_header, words
from common.notes_engine import references_from_chunks

_BROAD = set("general topic chapter unit lesson lecture note course material slide example "
             "question concept clarification introduction overview summary method problem "
             "test other unknown classifier data system signal representation analysis".split())
_PAIR = re.compile(r"\s*(?:[,;/，、&]|\b(?:vs\.?|and|versus)\b)\s*", re.I)
_SHORT = re.compile(r"(?:what (?:is|does) (?:it|this|that)(?: mean)?|explain (?:it|this|that)|"
                    r"how does (?:it|this|that) work|define (?:it|this|that))\W*", re.I)
_COMPARE = re.compile(r"\b(?:compare|different|difference|contrast|differ)\b", re.I)


def _terms(text):
    # Topics are stored in lower case. Use identical morphology on both sides.
    return set(words(text.casefold()))


def _units(chunks):
    return strip_header([r["excerpt"] for r in references_from_chunks(chunks)])


def _compounds(text):
    return set(re.findall(r"\b[a-z]+(?:[-–—][a-z]+)+\b", re.sub("[–—]", "-", text.casefold())))


def _context(question, topic):
    """Resolve only explicit references, never replace an already specific question."""
    if _SHORT.fullmatch(question.strip()):
        groups = [topic]
    elif not words(question) and _COMPARE.search(question):
        groups = _PAIR.split(topic)
        if len(groups) != 2:
            return []
    else:
        return []
    if any(not (_terms(g) - _BROAD) for g in groups):
        return []
    if len(groups) == 2 and _terms(groups[0]) == _terms(groups[1]):
        return []
    return groups


def _key(chunk):
    return chunk.get("chunk_id") or (chunk.get("document_id"), chunk.get("page"), chunk.get("text"))


def _context_candidates(resolved, chunks):
    # A comparison may need separate definitions ranked below the first eight.
    if len(chunks) <= 8:
        return chunks
    picks = select_passages(resolved, references_from_chunks(chunks))
    required = {p.ref - 1 for p in picks}
    indices = sorted(range(len(chunks)), key=lambda i: i not in required)[:8]
    return [chunks[i] for i in sorted(indices)]


def retrieve_notes(client, question, chapter, topic):
    """Return search metadata and the effective question."""
    primary = client.search(question, chapter, 8, {})
    initial = primary.get("results", [])
    audit = dict(original=[c.get("page") for c in initial], assisted=[], extra_search=False,
                 effective=question, bonus=0.0, terms=[], source="question")
    search = dict(primary, topic_audit=audit)

    def original(reason):
        audit["reason"] = reason
        if _SHORT.fullmatch(question.strip()) or (not words(question) and _COMPARE.search(question)):
            audit["source"] = "clarify"
        return search, question

    topic = " ".join((topic or "").split())
    hints = _terms(topic)
    audit["terms"] = sorted(hints)
    if not (hints - _BROAD) or len(hints) > 6 or topic.casefold() == question.casefold():
        return original("Empty, generic or copied topic")

    context = _context(question, topic)
    query = _terms(question)
    if not context and (not query or _SHORT.fullmatch(question.strip())):
        return original("Insufficient context")
    if not context and hints <= query:
        return original("Topic already in question")

    # With a missing subject, require all supplied concepts in locally eligible passages.
    if context:
        audit["extra_search"] = True
        try:
            lookup = client.search(topic, chapter, 16 if len(context) == 2 else 8, {})
        except KnowledgeServiceError:
            return original("Optional search unavailable")
        chunks = lookup.get("results", [])
        if any(c.get("chapter_id", chapter) != chapter for c in chunks):
            return original("Chapter mismatch")
        resolved = ("Compare " + " and ".join(context) if len(context) == 2 else
                    re.sub(r"\b(?:it|this|that)\b", lambda _: topic, question, count=1, flags=re.I))
        chunks = _context_candidates(resolved, chunks)
        evidence = select_passages(resolved, references_from_chunks(chunks))
        if not all(any(_terms(group) <= _terms(p.text) for p in evidence) for group in context):
            return original("Topic not grounded in selected passages")
        audit.update(reason="Resolved explicit reference", source="topic", effective=resolved,
                     assisted=[c.get("page") for c in chunks])
        return dict(lookup, results=chunks, topic_audit=audit), resolved

    # A hint can promote a passage only if that passage independently supports the question.
    names = {w.casefold() for w in named_terms(question)} & query
    if names and hints.isdisjoint(query):
        return original("Preserved explicit question names")
    if _compounds(question) and _compounds(topic) - _compounds(question):
        return original("Preserved explicit compound")
    initial_units = [_terms(t) for t in _units(initial)]
    best = max((len(t & query) for t in initial_units), default=0)
    required = max(1 if hints & query else 2, math.ceil(best * 2 / 3))

    def matches(text):
        terms = _terms(text)
        if not (hints <= terms and len(terms & query) >= required
                and (query - hints) & terms and names <= terms):
            return False
        # Unrelated bullets on the same slide should not combine into a strong match.
        if hints.isdisjoint(query):
            lines = re.split(r"[•◼\uf06e]+", text)
            return any(hints <= _terms(line) and len(query & _terms(line)) >= 2 for line in lines)
        return True

    candidates = list(initial)
    if not any(matches(t) for t in _units(initial)):
        audit["extra_search"] = True
        try:
            lookup = client.search(topic, chapter, 8, {})
        except KnowledgeServiceError:
            return original("Optional search unavailable")
        seen = {_key(c) for c in candidates}
        extra = lookup.get("results", [])
        for c, text in zip(extra, _units(extra)):
            if c.get("chapter_id", chapter) != chapter or _key(c) in seen or not matches(text):
                continue
            candidates.append(c)
            audit["added"] = c.get("page")
            break
    units = _units(candidates)
    supported = [i for i, t in enumerate(units) if matches(t)]
    if not supported or len(supported) > max(2, len(candidates) // 2):
        audit.pop("added", None)
        return original("No selective corroboration")
    bonus = 0.75 if len(hints) >= 2 else 0.30
    scores = [1 / math.sqrt(i+1) + (bonus if i in supported else 0) for i in range(len(units))]
    order = sorted(range(len(scores)), key=lambda i: -scores[i])[:8]
    search["results"] = [
        dict(candidates[i], question_rank=i+1 if i < len(initial) else None,
             topic_terms=sorted(hints) if i in supported else [], topic_rank_score=scores[i]) for i in order
    ]
    if len(initial) in order:
        added = candidates[-1]
        pool = list(primary.get("pool", []))
        if pool and added.get("chunk_id") and all(c.get("chunk_id") != added["chunk_id"] for c in pool):
            pool.append({k: added.get(k) for k in ("chunk_id", "page", "relevance")})
            search["pool"] = pool
            search["candidate_count"] = len(pool)
    audit.update(reason="Corroborated topic", bonus=bonus, source="combined",
                 assisted=[candidates[i].get("page") for i in order if i in supported])
    return search, question
