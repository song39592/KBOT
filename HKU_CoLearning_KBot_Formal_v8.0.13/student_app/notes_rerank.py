"""Passage scoring for opt-in V6 lab runs. No labels, page numbers or answer keys."""
from math import sqrt
import re
from statistics import median
from time import perf_counter

from common.notes_evidence import words


class EvidenceReranker:
    def __init__(self, encoder, *, expand, semantic=True):
        self.encoder = encoder
        self.expand = expand
        self.semantic = semantic
        self.elapsed = 0

    def score(self, question, pool):
        start = perf_counter()
        scores = (self.encoder.passage_scores(question, [p.text for p in pool])
                  if self.semantic else [0.0] * len(pool))
        center = median(scores)
        self.query_terms = set(words(question))
        no_lexical_pick = not any(p.eligible for p in pool)
        # Only explicit uppercase terms. Do not treat every capitalized word as a name.
        acronyms = {a.lower() for a in re.findall(r"\b[A-Z]{3,}\b", question) if words(a)}
        present = set().union(*(p.hits for p in pool))
        unsupported = bool(acronyms) and acronyms.isdisjoint(present)
        details = {}
        for p, cosine in zip(pool, scores, strict=True):
            delta = max(-0.25, min(0.25, 2 * (cosine - center)))
            before = p.reason or "Eligible"
            base = p.score
            p.score = 0.5 * base + 0.40 / sqrt(p.ref) + delta
            if self.expand:
                if unsupported:
                    p.reason, p.eligible = "Unmatched acronym", False
                elif (p.reason == "No content match" and not acronyms and self.query_terms
                      and len(words(p.text)) >= 6 and (
                          (p.ref <= 2 and cosine >= 0.60 and cosine - center >= 0.04
                           and cosine >= max(scores) - 0.02)
                          or (no_lexical_pick and p.ref == 1 and cosine >= 0.50
                              and cosine - center >= 0.015 and cosine >= max(scores) - 0.03))):
                    p.reason, p.eligible = "", True
            details[id(p)] = dict(base_score=base, passage_cosine=cosine if self.semantic else None,
                                  semantic_delta=delta,
                                  initial_gate=before, recovered=p.eligible and not p.hits)
        self.elapsed = round((perf_counter() - start) * 1000, 3)
        return details

    def complement(self, p, selected, novel):
        """Allow a second page for a short two-concept comparison. Keep V3's other rules."""
        return (len(selected) == 1 and len(self.query_terms) == 2
                and len(selected[0].hits) == len(novel) == 1
                and p.score >= 0.55 * selected[0].score)
