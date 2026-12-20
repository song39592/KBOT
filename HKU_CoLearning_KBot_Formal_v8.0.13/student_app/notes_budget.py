"""Candidate budgets for local V7. The V4 topic decision precedes every cut."""
import re
import sys

from common.notes_evidence import words
from knowledge_service.retrieval import tokens

BUDGETS = {"V7-A": 4, "V7-B": 8, "V7-C": 12, "V7-D": 16, "V7-E": 24,
           "V7-F": "chapter", "V7-G": "adaptive"}


def budget(strategy, question, prefix, total):
    policy = BUDGETS[strategy]
    if policy == "chapter":
        return total, "Full indexed chapter"
    if policy != "adaptive":
        return policy, f"Fixed {policy}"
    # Use cosine, never interpret rank fusion as a probability.
    scores = sorted((c["semantic_relevance"] for c in prefix
                     if c.get("semantic_relevance") is not None), reverse=True)
    n = len(set(words(question)))
    contrast = re.search(r"\b(compare|contrast|between|versus|vs|differences?|differ|both|each)\b", question, re.I)
    compound = (len(set(re.findall(r"\b\d+\.\d+\b", question))) >= 2 or
                re.search(r"\b(?:and|then)\s+(?:how|why|what|which|where|explain|identify|separately)\b",
                          question, re.I))
    if compound or n >= 13:
        k, reason = 16, "Multiple requests or long query"
    elif contrast or n >= 9:
        k, reason = 12, "Comparison or detailed query"
    elif n <= 4:
        k, reason = 4, "Short query"
    else:
        k, reason = 8, "Standard query"
    if scores:
        gap = scores[0] - scores[min(3, len(scores)-1)]
        reason += f" | cosine {scores[0]:.3f}, spread {gap:.3f}"
        if scores[0] < 0.55 or gap < 0.025:
            k = {4: 8, 8: 12, 12: 16, 16: 24}[k]
            reason += " | weak or flat, expand one step"
    return k, reason


def extend(prefix, pool, overflow, limit):
    """Continue the diversity rule after the frozen prefix, then append the route overflow."""
    chosen = list(prefix[:limit])
    if len(chosen) >= limit:
        return chosen
    seen = {c["chunk_id"] for c in chosen}
    remaining = {c["chunk_id"]: c for c in pool if c["chunk_id"] not in seen}
    terms = {i: set(tokens(c["text"])) for i, c in remaining.items()}
    overlap = dict.fromkeys(remaining, 0.0)
    pages = set()
    def observe(c):
        pages.add(c["page"])
        current = set(tokens(c["text"]))
        for i in remaining:
            intersection = len(terms[i] & current)
            if intersection:
                overlap[i] = max(overlap[i], intersection / (len(terms[i]) + len(current) - intersection))

    for c in chosen:
        observe(c)
    while remaining and len(chosen) < limit:
        def utility(i):
            c = remaining[i]
            return c["relevance"] - 0.34 * overlap[i] - (0.16 if c["page"] in pages else 0)
        i = max(remaining, key=utility)
        score = utility(i)
        best = remaining.pop(i)
        chosen.append(dict(best, selection_score=round(score, 6)))
        observe(best)
    if len(chosen) < limit:
        ids = {c["chunk_id"] for c in chosen}
        chosen.extend(c for c in overflow if c["chunk_id"] not in ids)
    return chosen[:limit]


def apply_budget(search, strategy, question):
    pool, overflow = search.pop("_budget_pool")
    prefix = search["results"]
    k, reason = budget(strategy, question, prefix, len(pool) + len(overflow))
    chosen = extend(prefix, pool, overflow, k)
    search["results"] = chosen
    listed = {c["chunk_id"] for c in search["pool"]}
    additions = [c for c in chosen if c["chunk_id"] not in listed]
    if additions:
        search["pool"] = search["pool"] + [{key: c[key] for key in ("chunk_id", "page", "relevance")}
                                            for c in additions]
        search["candidate_count"] = len(search["pool"])
    return dict(requested_k=k, actual_k=len(chosen), budget_reason=reason,
                chapter_chunks=len(pool) + len(overflow), overflow_count=len(additions))


def working_set_mib():
    """Snapshot of process resident memory. Not a per-request allocation or peak."""
    if sys.platform != "win32":
        return None
    import ctypes as ct

    class Counters(ct.Structure):
        _fields_ = [("cb", ct.c_ulong), ("faults", ct.c_ulong), ("peak", ct.c_size_t),
                    ("rss", ct.c_size_t), ("rest", ct.c_size_t * 6)]

    counters = Counters()
    counters.cb = ct.sizeof(counters)
    if ct.windll.psapi.GetProcessMemoryInfo(ct.c_void_p(-1), ct.byref(counters), counters.cb):
        return round(counters.rss / 1048576, 2)
    return None
