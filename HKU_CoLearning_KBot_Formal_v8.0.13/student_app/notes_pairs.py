"""Shared two-part query and evidence rules for the lab and offline replay."""
import re
from collections import defaultdict
from dataclasses import dataclass
from math import sqrt
from statistics import median

from common.notes_evidence import words

# Match a literal heading first. For interleaved text require a recurring layout,
# including the same inserted characters, with different example numbers.
_NUMBER = r"\d+(?:\.\d+)+"
_PAIR = re.compile(rf"\bexamples?\s+({_NUMBER})\s*(?:and|versus|vs\.?|&|,)\s*(?:example\s+)?({_NUMBER})(?!\d|\.\d)", re.I)
_CLEAN = re.compile(rf"^(?:\d+(?:\.\d+)*\.?\s+)?example\s*({_NUMBER})\b", re.I)
_NOISY = re.compile(r"^.{0,5}?" + ".{0,2}?".join("example") +
                    r".{0,2}?(\d+)[^\d.]{0,2}\.[^\d.]{0,2}(\d+)", re.I)
_ANSWER = re.compile(r"\b(?:ans(?:wer)?|solution)\s*:", re.I)


@dataclass(frozen=True)
class Segment:
    page: int
    text: str
    rank: int = 0
    heading: str = ""
    key: str = ""


def example_labels(chunks):
    """Group heading identities separately from explicit worked answers."""
    clean, layouts, answers = defaultdict(set), defaultdict(list), defaultdict(list)
    for chunk in chunks:
        for line in chunk.text.splitlines()[:3]:
            if m := _CLEAN.match(line.strip()):
                clean[m[1]].add(chunk.page)
            elif m := _NOISY.match("".join(line.split())):
                layout = re.sub(r"\d+", "#", m[0].casefold())
                layouts[layout].append((m[1] + "." + m[2], chunk.page))
        if m := _ANSWER.search(chunk.text):
            answer = chunk.text[m.end():].strip()
            if len(set(words(answer))) >= 3 and not answer.endswith("?"):
                answers[chunk.page].append(Segment(chunk.page, answer, key=chunk.key))
    for items in layouts.values():
        if len({n for n, _ in items}) >= 2:
            for number, page in items:
                clean[number].add(page)
    labels = defaultdict(set)
    for number, pages in clean.items():
        for page in pages:
            labels[page].add(number)
    return clean, labels, answers


def example_index(chunks):
    """Only index an explicit answer on the same page as the heading."""
    clean, labels, answers = example_labels(chunks)
    index = {}
    for number, pages in clean.items():
        valid = [p for p in pages if answers[p]]
        if len(valid) == 1 and len(labels[valid[0]]) == 1 and len(answers[valid[0]]) == 1:
            index[number] = answers[valid[0]][0]
    return index


def example_numbers(question):
    pair = _PAIR.search(question)
    if pair and len(set(pair.groups())) == 2 and not re.match(
            rf"\s*(?:,\s*(?:and\s+)?|and|&|vs\.?)\s*(?:example\s+)?{_NUMBER}", question[pair.end():], re.I):
        return pair.groups()
    return None


def split_comparison(question):
    """Shared context for named pairs, or two explicit clauses."""
    m = re.match(r"^(?:compare|contrast)\s+(.+)", question.strip(), re.I)
    if not m:
        return None
    body = m[1].rstrip("?.")
    pair = re.search(r"\b([A-Z]{2,})\s+(?:and|versus|vs\.?)\s+([A-Z]{2,})\b", body)
    if pair:
        return tuple(body[:pair.start()] + term + body[pair.end():] for term in pair.groups())
    parts = re.split(r"\s+(?:with|versus|vs\.?)\s+", body, maxsplit=1, flags=re.I)
    if len(parts) == 2 and all(len(words(p)) >= 2 for p in parts):
        return tuple(parts)
    return None


def comparison_pair(parts, segments, anchor, encoder):
    """Keep the existing citation. Only supplement it with a distinct, competitive passage."""
    if len({s.page for s in segments}) < 2:
        return []
    terms = [set(words(p)) for p in parts]
    if not all(terms[i] - terms[1-i] for i in (0, 1)):
        return []
    texts = [s.text for s in segments]
    scores = []
    for i, query in enumerate(parts):
        cosine = encoder.passage_scores(query, texts)
        other = terms[1-i] - terms[i]
        cuts = max(0.60, median(cosine))
        options = {}
        for s, c in zip(segments, cosine, strict=True):
            if c < cuts:
                continue
            body = set(words(s.text.removeprefix(s.heading)))
            # Prefer passages specific to this side of the comparison.
            options[s] = c + 0.04 / sqrt(s.rank) - 0.04 * bool(body & other)
        scores.append(options)
    pairs = [(u + v, left, right) for left, u in scores[0].items() for right, v in scores[1].items()
             if left.page != right.page and anchor in (left.page, right.page)
             and left.text.casefold() != right.text.casefold()]
    if not pairs:
        return []
    _, left, right = max(pairs, key=lambda item: item[0])
    return [left, right]


def propose(question, cited, segments, index, encoder):
    # Deliberately exclude case identifiers, gold pages, sample category and expected answer.
    if numbers := example_numbers(question):
        pair = [index[n] for n in numbers if n in index]
        if len({s.page for s in pair}) == 2:
            return "numbered examples", numbers, pair
        return "incomplete example evidence", numbers, []
    parts = split_comparison(question)
    if parts and len(cited) == 1:
        return "comparison", parts, comparison_pair(parts, segments, cited[0], encoder)
    return "unchanged", [], []
