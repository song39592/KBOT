"""V3: extractive reranking of the supplied Notes excerpts. No gold labels or API calls."""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from knowledge_service.retrieval import STOPWORDS

# Ignore question scaffolding for matching, but leave the quoted text intact.
_IGNORE = STOPWORDS | set("""
about after all also an any before between both called certain chapter compare
compared comparison contrast course describe difference differences different do does
each either else exactly first following give given gives get had has have here how
identify if in include into its lecture like list listed main many more most
my name only other our out over per provide question relate related represent
respectively same second should show shown slide slides some such than their them
then these they those three through two under use used using versus vs way we will
without your you
""".split())
_WORD = re.compile(r"[a-zA-Z][a-zA-Z0-9]*")
_BULLET = re.compile(r"[•◼\uf06e]+")
_LABEL = re.compile(
    r"(?:^|[.!?•◼\uf06e]\s*)\s*(?:\d+(?:\.\d+)*\.?\s+)?"
    r"([\w -]{1,55}?)\s*(?::|\b(?:is defined as|means|refers to|states|represents|is|are)\s+)", re.I)
_OVERVIEW = re.compile(r"\b(?:summary|contents|outline|learning objectives|further reading|exercises?)\b", re.I)
_STEPS = re.compile(r"\b1\.\s*\D.+?\b2\.\s*\D")
_COMPOUND = re.compile(r"\b[A-Z][a-z]{2,}[-–—][A-Z][a-z]{2,}\b")
_OPTIONS = re.compile(r"\([Aa]\).+?\([Bb]\)")
_EXERCISE_REQUEST = re.compile(r"\b(?:exercise|quiz|practice|problem set|multiple choice|question number)\b", re.I)
_SOLUTION = re.compile(r"\b(?:solution|worked example|answer key|correct answer is)\b", re.I)
_RELATION = re.compile(r"\b(?:is|are|means|states|represents|refers|because|since|therefore|uses|cannot)\b|[:=]", re.I)


def words(text):
    terms = []
    for raw in _WORD.findall(re.sub(r"['’]s\b", "", text)):
        word = raw.lower()
        if len(word) < 2 or word in _IGNORE:
            continue
        if len(word) > 4 and word.endswith("ies"):
            word = word[:-3] + "y"
        elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "is", "us")) and not raw.isupper():
            word = word[:-1]
        terms.append(word)
    return terms


def strip_header(excerpts):
    """Remove a long recurring prefix only at a word boundary, keeping original offsets in the source."""
    prefixes = Counter()
    for text in excerpts:
        for m in re.finditer(r"\s+", text[:151]):
            if m.start() >= 45:
                prefixes[text[:m.end()]] += 1
    header = max((p for p, n in prefixes.items() if n >= max(3, len(excerpts)*0.6)),
                 key=len, default="")
    return [text.removeprefix(header).strip() or text for text in excerpts]


def passages(text):
    # Keep short slides and numbered procedures together. Split longer prose at natural breaks.
    while len(text) > 560:
        breaks = [m.start() for m in re.finditer(r"\s+(?=[•◼\uf06e])|(?<=[.!?])\s+", text[:561])
                  if m.start() >= 220]
        cut = breaks[-1] if breaks else text.rfind(" ", 220, 561)
        if cut < 0:
            break
        yield text[:cut]
        text = text[cut:].lstrip()
    if text:
        yield text


def explicit_labels(text):
    return {word for m in re.finditer(r"(?:^|[•◼])\s*([\w -]{2,32}):", text)
            for word in words(m[1]) if len(words(m[1])) == 1}


def defined_terms(text):
    """Terms directly labelled or defined, as opposed to incidental mentions."""
    focus = set()
    for m in _LABEL.finditer(text):
        if re.search(r"\b(?:is|are)\s+$", m[0], re.I) and re.match(r"called\b", text[m.end():], re.I):
            continue
        label = words(m[1])
        if len(label) <= 3:
            focus.update(label)
    for m in re.finditer(r"\b(?:is|are)\s+(?:called\s+|the\s+)([\w -]{2,48})(?=[.!?•◼]|$)", text, re.I):
        focus.update(words(m[1]))
    return focus


def focus_terms(text, query):
    focus = defined_terms(text)
    heading = _BULLET.split(text, 1)[0]
    if len(heading) < 80 and heading != text:
        focus.update(words(heading))
    return focus & query


@dataclass
class Passage:
    ref: int
    text: str
    hits: set[str]
    focus: set[str]
    score: float
    quality: float
    coverage: float
    eligible: bool
    reason: str
    utility: float | None = None
    gain: list[str] | None = None
    order: int | None = None
    topic_bonus: float = 0.0


def named_terms(question):
    return set(words(" ".join(re.findall(r"\b[A-Z][A-Za-z]+\b", question))))


def rank_passages(question, references, *, review_unmatched=False):
    ordered = words(question)
    query = set(ordered)
    texts = strip_header([r["excerpt"] for r in references])
    freq = Counter(w for t in texts for w in set(words(t)) & query)
    weights = {w: 1 + math.log((len(texts)+1)/(1+freq[w])) for w in sorted(query)}
    pairs = set(zip(ordered, ordered[1:]))
    names = named_terms(question)
    identifiers = set(re.findall(r"\b\d+\.\d+\b", question))
    compounds = [set(words(m)) for m in _COMPOUND.findall(question) if len(words(m)) == 2]
    other_names = names - set().union(*compounds)
    compare = bool(re.search(r"\b(?:and|compare|versus|vs)\b", question, re.I))
    wants_exercise = bool(_EXERCISE_REQUEST.search(question))
    wants_steps = bool(re.search(r"\b(?:steps?|procedure|how)\b", question, re.I))
    for rank, (ref, text) in enumerate(zip(references, texts), 1):
        for part in passages(text):
            seq = words(part)
            hits = query.intersection(seq)
            focus = focus_terms(part, query)
            coverage = sum(weights[w] for w in sorted(hits)) / (sum(weights.values()) or 1)
            phrase = bool(pairs.intersection(zip(seq, seq[1:])))
            explanation = bool(_RELATION.search(part))
            steps = bool(_STEPS.search(part))
            overview = bool(_OVERVIEW.search(part[:90]) or re.search(
                r"(?:^|:\s*)definitions?(?: and [a-z]+)? of\b", part[:90], re.I))
            listing = overview and len(part) < 130 and not re.search(r"\b(?:means|refers to|is|are|states)\b", part, re.I)
            quality = (0.10 * explanation + 0.10 * bool(focus) + 0.10 * (steps and wants_steps)
                       - 0.28 * overview - 0.25 * part.endswith("?"))
            quality += 0.15 * bool(names & hits)
            quality += 0.30 * bool(identifiers.intersection(re.findall(r"\b\d+\.\d+\b", part)))
            score = 0.55 * coverage + 0.23 / math.sqrt(rank) + 0.12 * phrase + quality
            reason = ""
            if not hits and not review_unmatched:
                reason = "No content match"
            elif not wants_exercise and not _SOLUTION.search(part) and (
                    ("?" in part and _OPTIONS.search(part))
                    or re.match(r"(?:problem set|exercises?)\s*:", part, re.I)):
                reason = "Unsolved exercise"
            elif not wants_exercise and sum(
                    len(words(item)) >= 2 and item.split(":")[0].isupper()
                    for item in _BULLET.split(part)[1:]
                    if ":" in item and item.split(":", 1)[1].strip().lower() in {"", "table entry."}
            ) >= 3:
                reason = "Heading list without explanation"
            elif listing and not wants_exercise:
                reason = "Overview without explanation"
            elif compounds and not any(c <= hits for c in compounds) and not (compare and other_names & hits):
                reason = "Missing named compound"
            elif len(part) < 12 or (not wants_exercise and part.endswith("?") and not re.search(r"[.!]\s", part)) or (hits and score < 0.26):
                reason = "Weak passage"
            elif not hits:
                reason = "No content match"
            yield Passage(ref["reference_id"], part, hits, focus, score, quality, coverage, not reason, reason)


_MULTI = re.compile(r"\b(?:and|versus|vs|compare|between|both|contrast|relationship|related|differs?|comparison)\b", re.I)


def adds_direct_evidence(passage, direct, novel, named):
    if not direct:
        return False
    if direct & named and _STEPS.search(passage.text):
        return True
    defined = direct & defined_terms(passage.text)
    # An explicit definition can cover a term that was merely mentioned by the first excerpt.
    if not defined:
        return False
    if defined & (novel | explicit_labels(passage.text)):
        return True
    return any(defined.intersection(words(m[1])) for m in _LABEL.finditer(passage.text)
               if re.search(r"\b(?:states|means|refers to|is defined as)\s+$", m[0], re.I))


def select_passages(question, references, trace=None, *, topic_by_ref=None, reranker=None):
    """Greedy selection with explicit credit for newly covered query terms and definitions."""
    pool = list(rank_passages(question, references, review_unmatched=bool(reranker and reranker.expand)))
    details = reranker.score(question, pool) if reranker and pool else {}
    for passage in pool:
        hints = (topic_by_ref or {}).get(passage.ref)
        if passage.eligible and hints and set(hints) <= set(words(passage.text.casefold())):
            passage.topic_bonus = 0.12 if len(hints) >= 2 else 0.05
    selected = []
    # A new heading alone is too weak to justify another citation.
    named = named_terms(question)
    multiple = bool(_MULTI.search(question))
    covered, focused = set(), set()
    remaining = [p for p in pool if p.eligible]

    def utility(p):
        return p.score + p.topic_bonus + 0.07 * min(3, len(p.hits - covered)) + 0.06 * bool(p.focus - focused)

    while remaining and len(selected) < 3:
        best = max(remaining, key=utility)
        remaining.remove(best)
        novel = best.hits - covered
        direct = best.focus - focused
        best.utility = utility(best)
        best.gain = sorted(novel)
        if not selected:
            best.reason = "Highest evidence utility"
        elif any(best.text.casefold() == p.text.casefold() for p in selected):
            best.reason = "Duplicate passage"
            continue
        elif (reranker and reranker.expand and multiple and novel
              and reranker.complement(best, selected, novel)):
            best.reason = "Complementary pair"
        elif (multiple and (novel or len(selected) == 1) and best.score >= 0.38 * selected[0].score
              and adds_direct_evidence(best, direct, novel, named)):
            best.reason = "New direct evidence"
        elif multiple and novel and best.score >= 0.55 * selected[0].score and (
                novel & named or (len(novel) >= 2 and len(best.hits) >= 3)
                or (len(best.hits) >= 4 and novel & direct)):
            best.reason = "New query coverage"
        else:
            best.reason = "Insufficient coverage gain"
            continue
        best.order = len(selected) + 1
        selected.append(best)
        covered.update(best.hits)
        focused.update(best.focus)
    if trace is not None:
        method = "V3 evidence coverage"
        if reranker:
            method = "Semantic evidence" if reranker.semantic else "Rank control"
        trace.update(method=method, sentences=[
            dict(ref=p.ref, text=p.text, score=p.score) for p in selected],
            decisions=[dict(ref=p.ref, text=p.text, score=p.score, kept=p in selected,
                            reason=p.reason or "Three passages selected", quality=p.quality, order=p.order, topic_bonus=p.topic_bonus,
                            coverage=p.coverage, utility=p.utility, gain=p.gain,
                            hits=sorted(p.hits), focus=sorted(p.focus), **details.get(id(p), {}))
                       for p in pool])
    return selected


def missing_compounds(question, selected):
    matched = set().union(*(p.hits for p in selected))
    return [term for term in _COMPOUND.findall(question)
            if len(words(term)) == 2 and not set(words(term)) <= matched]
