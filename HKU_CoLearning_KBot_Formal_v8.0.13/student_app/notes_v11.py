"""Experimental Notes V11. Rank evidence inside one chapter, then quote the original chunks."""
from collections import Counter
from math import log
import re

from common.notes_evidence import words
from student_app.notes_grounding import (
    _EX, _examples, _scorer, _source, kind, normalize, page_index, page_text,
)
from student_app.notes_pairs import example_numbers


_CLAUSE = re.compile(
    r"(?:[,;]?\s+(?:and|then|also)\s+|[?;]\s*)(?:then\s+)?"
    r"(?=(?:what|which|how|why|when|where|who|whose|explain|identify|give|find)\b)", re.I)
_COMPARE = re.compile(r"\b(?:compare|contrast|differences? between)\b", re.I)


def split_question(question):
    """Return two retrieval queries only for coordinated questions or comparisons."""
    text = question.strip().rstrip("?.")
    if pair := example_numbers(text):
        return tuple("Example " + n + ". " + text[:text.lower().find("example")] for n in pair)
    parts = _CLAUSE.split(text)
    if len(parts) == 1 and _COMPARE.search(text):
        parts = re.split(r"\s+(?:with|versus|vs\.?)\s+", text, maxsplit=1, flags=re.I)
        if len(parts) == 1:
            parts = re.split(r"\s+and\s+", text, flags=re.I)
            if len(parts) > 2:
                parts = [" and ".join(parts[:-1]), parts[-1]]
    if len(parts) == 1 and re.search(r"\brespectively\b", text, re.I):
        parts = re.split(r"\s+and\s+", text, maxsplit=1, flags=re.I)
    if len(parts) != 2 or not all(words(part) for part in parts):
        return None
    return tuple(x.strip() for x in parts)


def _top(scores, limit):
    return sorted(scores, key=scores.get, reverse=True)[:limit]


def clause_scores(encoder, parts, texts, current, ranked):
    """Each clause retrieves its own pages. Never confine it to the whole-question top hits."""
    dense = [dict(zip(texts, encoder.passage_scores(q, list(texts.values())), strict=True)) for q in parts]
    pool = set(current) | set(ranked[:5])
    for scores in dense:
        pool.update(_top(scores, 5))
    for p in current:
        pool.update(x for x in (p-1, p+1) if x in texts)
    pages = sorted(pool)
    scorer = _scorer(encoder)
    with encoder.lock:
        cross = [dict(zip(pages, scorer.scores(q, [texts[p] for p in pages]), strict=True)) for q in parts]
    return dense, cross


_GREEK = dict(zip(
    "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega".split(),
    "αβγδεζηθικλμνξοπρστυφχψω", strict=True))
_NAMES = re.compile(r"\\?\b(?:" + "|".join(_GREEK) + r")\b", re.I)
_VALUE = re.compile(r"(?<![\d.])(?P<num>[+-]?\d+(?:\.\d+)?)(?P<pct>\s*%)?(?!\d|\.\d)")
_STATEMENT = re.compile(r"\b(?:problem statement|statement of|initial conditions?|given data|problem setup)\b", re.I)
_OUTCOME = re.compile(r"\b(?:solution|results?|at the end|final|obtained|rejected|survives?|conclusion|calculated)\b", re.I)
_WORK = re.compile(r"\b(?:ans(?:wer)?|sol(?:ution)?|hence|therefore|consequently|thus|reject\w*)\b", re.I)
_CONT = re.compile(r"\b(?:continued|cont[.'’]|solution|answer)\b", re.I)
_NOISE = {"example", "use", "value", "find", "appear", "term", "give", "named", "work", "read", "tell"}
_ALIASES = {"tr": "trace", "det": "determinant", "var": "variance", "cov": "covariance",
            "omitted": "omit", "ignore": "omit", "skip": "omit", "alternative": "option"}
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
_ITEM = re.compile(r"\b("+"|".join(_ORDINALS)+r")\s+(sample|step|case|iteration|observation|trial)\b", re.I)


def _plain(text):
    s = normalize(text).casefold().replace("−", "-").replace("ϕ", "φ")
    return _NAMES.sub(lambda m: _GREEK[m[0].lstrip("\\")], s)


def _terms(text):
    # The shared word tokenizer normally drops the first letter of e.g. A-shares.
    phrases = re.findall(r"(?i)\b[a-z][-‐‑][a-z]{2,}\b", text)
    terms = {_ALIASES.get(w, w) for w in words(re.sub(r"\bnon[-‐‑](?=\w)","non",text,flags=re.I))}
    return (terms | {p.casefold().replace("‐", "-").replace("‑", "-") for p in phrases}) - _NOISE


def _item_match(question,text):
    if m := _ITEM.search(question):
        number = _ORDINALS.index(m[1].lower()) + 1
        return bool(re.search(rf"\b{m[2]}\s*#?\s*{number}\b",text,re.I))
    return False


def _numbers(text):
    # Simplify only the matching key, never the printed numeral in an excerpt.
    return {m["num"].lstrip("+") + ("%" if m["pct"] else "") for m in _VALUE.finditer(text)}


def _inputs(question):
    text = _EX.sub("", _plain(question))
    text = re.sub(r"\b[a-z]+\(\d+(?:,\s*\d+)*\)", "", text)
    return _numbers(text)


def _rate(value):
    signed = value[:-1]
    if not re.fullmatch(r"-?\d{1,6}(?:\.\d{1,6})?", signed):
        return ""
    return f"{float(signed)/100:.8f}".rstrip("0").rstrip(".")


def _math_score(question, text):
    """Score visible operands, signs and equation roles instead of isolated symbol counts."""
    nums = _inputs(question)
    q = _plain(question)
    s = _plain(text)
    found = _numbers(_EX.sub("", s))
    direct = len(nums & found)
    percent = {_rate(v) for v in nums if v.endswith("%")} - {""}
    calculated = any(percent and percent <= _numbers(window) and re.search(r"[+*/×−-]", window)
                     for window in re.findall(r"=[^=]{2,110}(?==)", s))
    score = 2 * direct + 7 * calculated
    if nums and re.search(r"\b(?:denominator|numerator)\b", q):
        for num, den in re.findall(r"\\(?:[dt]?frac)\s*\{([^{}]*)\}\s*\{([^{}]*)\}", s):
            role = den if "denominator" in q else num
            if nums & _numbers(role):
                score += 7
                break
    funcs = re.findall(r"\b([a-zα-ω])\s*\(\s*([a-z0-9]+)\s*\)", q)
    for var, arg in funcs:
        if re.search(rf"(?<!\w){var}\s*\(\s*{arg}\s*\)\s*=", s):
            score += 6
    if "=" in s:
        score += len(set(re.findall("[α-ω]", q)) & set(s))
        if nums and nums <= found and _item_match(question,s):
            score += 5
        if nums and nums <= found:
            score += 2 * len(_terms(question) & _terms(s) & {"determinant","trace","covariance","variance"})
    return score


def _select(page, question, *, formula=False):
    """Quote a real excerpt, with a separate equation only when it matches the request."""
    terms = _terms(question)
    def score(row):
        s = _source(row).text
        return (len(terms & _terms(s)) + _math_score(question, s)
                + 3 * _item_match(question,s) + bool(_OUTCOME.search(question) and _WORK.search(s)))
    body = [r for r in page if kind(r) == "body"]
    ocr = [r for r in page if kind(r) == "ocr" and len(terms & _terms(_source(r).text))>=2]
    primary = max((body + ocr) or page, key=score)
    selected = [primary]
    if formula:
        linked = [r for r in page if kind(r) == "math" and r is not primary and
                  _math_score(question, _source(r).text) >= 2]
        if linked:
            selected.append(max(linked, key=score))
    return [_source(r) for r in selected if _source(r).text]


def _example_pages(pages):
    # Also use the existing recurring-layout recognizer for interleaved slide headings.
    from student_app.notes_pairs import Segment, example_labels
    chunks = [Segment(p, r["text"], key=r["id"]) for p, part in pages.items()
              for r in part if kind(r) == "body"]
    index = example_labels(chunks)[1]
    return {p: _examples(part) | set(index.get(p, ())) for p, part in pages.items()}


def _paired(encoder, pages, texts, labels, question, parts, current, ranks, audit):
    """Jointly compare a pair to the best single-page explanation of the same clauses."""
    if pair := example_numbers(question):
        found = []
        for n in pair:
            group = [p for p in pages if labels[p] == {n} and _WORK.search(texts[p])]
            matching = [p for p in group if (_terms(question) & _terms(texts[p])) - {"solution","answer"}]
            if matching:
                group = matching
            if len(group) != 1:
                return
            found.append(group[0])
        if len(set(found)) == 2 and all("=" in texts[p] or (_terms(question) & _terms(texts[p])) for p in found):
            return "Two worked example headings", found
        return
    dense, cross = clause_scores(encoder, parts, texts, current, list(ranks))
    terms = [_terms(part) for part in parts]
    if not all(terms):
        return
    by_page = {p: _terms(s) for p,s in texts.items()}
    counts = Counter(w for group in by_page.values() for w in group)
    mention = set(_EX.findall(question))
    explicit = next(iter(mention)) if len(mention)==1 else None
    scope = list(cross[0])
    if explicit:
        anchored = [p for p in pages if labels[p] == {explicit}]
        if not anchored:
            return
        if len(anchored)>1:
            scope = [p for p in scope if p in anchored]
        if _STATEMENT.search(parts[0]) and _OUTCOME.search(parts[1]):
            first = _example_role(parts[0], pages, texts, labels)
            last = _example_role(parts[1] + " Example " + explicit, pages, texts, labels)
            if first and last and first != last:
                return "Statement and result in the same example", [first,last]
    if len(scope)<2:
        return
    support, distinct = [], []
    for i,part in enumerate(parts):
        top_d = max(dense[i].values())
        unique = terms[i]-terms[1-i]
        own = {}
        scores = {}
        for p in scope:
            s = texts[p]
            anchor = sum(min(2., log((len(pages)+1)/counts[w])) for w in unique & by_page[p])
            own[p] = set(unique & by_page[p])
            scores[p] = (0.57 * cross[i][p] + 16 * (dense[i][p]-top_d)
                         + 1.25 * min(4, anchor) + 0.6 * (p in current)
                         + 0.15 * max(-9, ranks.get(p, {}).get("guided", -9)))
            if explicit:
                if _EX.search(part) and p not in anchored:
                    scores[p] -= 10
                if _item_match(part,s):
                    scores[p] += 8
                    own[p].add("numbered item")
                if _STATEMENT.search(part):
                    scores[p] += 3 * (not _WORK.search(s) and not _CONT.search(s))
                if _OUTCOME.search(part):
                    scores[p] += 3 * bool(_WORK.search(s))
            if _OUTCOME.search(part):
                # A free variable followed by a numeric assignment is stronger than a mention.
                names = re.findall(r"\b([b-z])\b", part)
                if any(re.search(rf"\b{name}\s*=\s*[-+]?\d",s) for name in names):
                    own[p].add("assignment")
                    scores[p] += 4
        distinct.append(own)
        support.append(scores)
    x,y = support
    solo = max(x[p]+y[p] for p in scope)
    options = []
    for a in scope:
        for b in scope:
            if a == b or (x[a] < max(x.values())-3 or y[b] < max(y.values())-3):
                continue
            delta = min(x[a]-x[b], y[b]-y[a])
            if delta <= .35:
                continue
            novel = [bool(distinct[i][p]-distinct[i][other]) for i,(p,other) in enumerate(((a,b),(b,a)))]
            strong = [cross[i][p] > -4 and cross[i][p]-cross[i][other] > 1.5 for i,(p,other) in enumerate(((a,b),(b,a)))]
            if not all(novel[i] or strong[i] for i in (0,1)):
                continue
            shared = labels[a] & labels[b]
            if not any(strong) and not (all(novel) and (abs(a-b) <= 2 or shared)):
                continue
            if not ({a,b} & set(current)) and not (all(strong) and abs(a-b)<=2):
                continue
            if abs(a-b)>4 and not shared and not (all(strong) and all(novel) and
                                                    min(cross[0][a],cross[1][b])>0):
                continue
            if x[a]+y[b] < solo+1.:
                continue
            score = x[a]+y[b] + (1.6 if abs(a-b)==1 else .6 if abs(a-b)==2 else 0)
            options.append((score,a,b))
    audit["clauses"] = [dict(query=part, top=_top(scores,3)) for part,scores in zip(parts,support)]
    if options:
        options.sort(reverse=True)
        if len(options)>1 and options[0][0]-options[1][0]<.2:
            return
        _,a,b = options[0]
        audit["gain"] = round(x[a]+y[b]-solo,2)
        return "Independent evidence for both clauses", [a,b]


def _solution(text):
    return bool(re.search(r"\b(?:answer|solution|hence|thus|therefore|rejected|ans)\b\s*[:=]?", text, re.I)
                and "=" in text)


def _example_role(question, pages, texts, labels):
    numbers = set(_EX.findall(question))
    if len(numbers) != 1:
        return
    options = [p for p in pages if labels[p] == numbers]
    if len(options) < 2:
        return
    # An exercise statement and its worked continuation can repeat the problem verbatim.
    if _STATEMENT.search(question):
        first = min(options)
        if (not _solution(texts[first]) and re.search(r"\b(?:obtain|find|given|consider|suppose|calculate)\b", texts[first], re.I)
                and any(_solution(texts[p]) for p in options if p != first)):
            return first
    if _OUTCOME.search(question):
        symbols = set(re.findall("[α-ω]", _plain(question)))
        if symbols:
            matches = [p for p in options if all(re.search(fr"{symbol}\s*=\s*[-+]?\d", _plain(texts[p]))
                                                   for symbol in symbols)]
            if len(matches)==1:
                return matches[0]
        if re.search(r"\breject\w*\b", question, re.I):
            matches = [p for p in options if re.search(r"\breject\w*\b", texts[p], re.I)]
            if len(matches)==1:
                return matches[0]


def _formula_page(pages, question, topic, labels, ranks, current):
    nums = _inputs(question)
    symbols = re.findall("[α-ω]", _plain(question))
    if not nums and not symbols:
        return
    # A lone small integer is often a list item, subscript or page number.
    if len(nums) == 1 and not symbols and re.fullmatch(r"\d", next(iter(nums))):
        return
    requested = set(_EX.findall(question))
    if requested and not any(x == requested for x in labels.values()):
        return
    terms = _terms(question)
    context = _terms(topic)
    tokens = re.findall(r"[a-z]+", question.lower())
    initials = {"".join(w[0] for w in tokens[i:i+size]).upper()
                for size in (2,3,4) for i in range(len(tokens)-size+1)
                if all(len(w)>=3 for w in tokens[i:i+size])}
    choices = {}
    anchors = {}
    for p,part in pages.items():
        if requested and labels[p] != requested:
            continue
        values = [_source(r).text for r in part]
        score = max(_math_score(question, s) for s in values)
        if score < 2:
            continue
        txt = " ".join(values)
        overlap = _terms(txt)
        signals = ranks.get(p, {})
        related = max(signals.get("pair",-11),signals.get("guided",-11))
        # A matching decimal in an equation and an explicit acronym expansion
        # can connect a prose question to a symbol-heavy derivation.
        acronym = initials.intersection(re.findall(r"\b[A-Z]{2,4}\b", txt))
        if not terms & overlap and not context & overlap and related < -5 and score < 6 and not acronym:
            continue
        if not any(c in txt for c in "=:%") and not terms & overlap:
            continue
        support = (min(4,len(terms & overlap)) + 0.6 * min(2,len(context & overlap))
                   + .22 * max(-7,related) + .7 * _solution(txt))
        anchors[p] = score
        choices[p] = score + support
    if not choices:
        return
    winner = max(choices,key=choices.get)
    if winner in current:
        return
    prior = max((anchors.get(p,0) for p in current),default=0)
    if anchors[winner] <= prior:
        return
    if len(choices)>1 and choices[winner]-choices[_top(choices,2)[1]]<.25:
        return
    if anchors[winner] < 6:
        if nums and len(nums)>1 and anchors[winner] < 2 * len(nums):
            return
        if len(choices)>1 and choices[winner]-choices[_top(choices,2)[1]]<1:
            return
    return winner


# Explicit requests for a particular measurable attribute need a mention of the attribute.
# A page on the general subject alone cannot establish a version number or a stated price.
_ATTRIBUTE = re.compile(
    r"\b(?:versions?|rates?|fees?|costs?|commissions?|limit|penalt(?:y|ies)|"
    r"tolerances?|thresholds?|deadlines?|quotas?|percentiles?|seeds?|urls?)\b", re.I)
_SPECIFIC = re.compile(
    r"\b(?:precise|exact|specified|prescribed|required|per|how much|what is the|"
    r"which|actual|number|specify|version)\b", re.I)


def _attribute_missing(question, texts):
    if not _SPECIFIC.search(question):
        return False
    focus = _ATTRIBUTE.search(question)
    if not focus:
        return False
    semantic = re.compile(r"\b(?:fee|commission|cost|price|charge|expense)s?\b", re.I)
    price = semantic.fullmatch(focus[0])
    if price and any(re.search(r"(?:[$€£¥]\s*\d|\d\s*(?:USD|EUR|GBP|dollars?))",s,re.I) for s in texts):
        return False
    if focus[0].casefold().startswith("rate") and any("%" in s for s in texts):
        return False
    if focus[0].casefold().startswith("url") and any(re.search(r'https?://|www\.', s, re.I) for s in texts):
        return False
    target = set(words(focus[0]))
    return bool(target) and not any(
        (semantic.search(s) if price else target & set(words(s))) for s in texts)


def _concepts(s):
    return {w.removesuffix("ity") if len(w)>8 else w for w in _terms(s)}


def _semantic_page(question, topic, current, ranks, texts):
    """Require ranking agreement and a separate textual or dense signal."""
    if len(current)!=1 or len(ranks)<2 or current[0] not in ranks:
        return
    # The student endpoint fills an omitted topic with the question itself.
    # In that case a matching word cannot also count as a separate topic cue.
    if normalize(topic or "").casefold() == normalize(question).casefold():
        topic = ""
    prior=current[0]
    raw = {p:v["pair"] for p,v in ranks.items()}
    guided = {p:v["guided"] for p,v in ranks.items()}
    winner = max(raw,key=raw.get)
    # Topic can break a tie, but cannot supply the answer. Compare the
    # unhinted query with the topic-conditioned query using both models.
    plain = {p:v["body"] for p,v in ranks.items()}
    dense = {p:v["topic"] for p,v in ranks.items()}
    if (winner!=prior and winner==max(plain,key=plain.get)==max(dense,key=dense.get)
            and winner in _top(guided,2) and plain[winner]-plain[prior]>.075
            and dense[winner]-dense[prior]>.075 and _concepts(topic) & _concepts(texts[winner])):
        return winner
    # A low full-page score can hide a short answer. Recover an unambiguous
    # sentence that contains two independently rare cues missing from the prior.
    if raw[prior]<-3 and not _EX.search(question):
        cues = _terms(question) - _terms(texts[prior])
        if len(cues)>=2:
            groups = {p:_terms(t) & cues for p,t in texts.items()}
            counts = Counter(w for group in groups.values() for w in group)
            rare = {w for w in cues if counts[w] <= max(2,len(texts)//10)}
            strong = [p for p in texts if len(groups[p] & rare)>=2 and
                      any(len(_terms(s) & rare)>=2 for s in re.split(r"[.!?;]\s+",texts[p]))]
            if len(strong)==1 and _terms(topic) & _terms(texts[strong[0]]):
                return strong[0]
    if winner == prior or winner != max(guided,key=guided.get):
        return
    if min(raw[winner]-raw[prior], guided[winner]-guided[prior]) < .85:
        return
    # A repeated heading in a different chapter segment must not be enough.
    lexical = _terms(question) & _terms(texts[winner])
    if (raw[winner] > -6.5 and winner in _top(dense,3) and
            (lexical or raw[winner]-raw[prior] > 3)):
        return winner
    if (raw[winner] > -3 and guided[winner] > -3 and
            len(lexical - _terms(texts[prior])) >= 2 and _terms(topic) & _terms(texts[winner])):
        return winner


def review(encoder, rows, question, topic, current, routes, audit):
    """Return a choice with original chunk keys or None to keep the V10 result."""
    if not current or len(current)>2 or not rows:
        return
    if len({(r["document_id"],r["chapter_id"]) for r in rows}) != 1:
        return
    pages = {p:rr for (_,p),rr in page_index(rows).items()}
    if not all(isinstance(p,int) and p>0 for p in pages) or not set(current)<=pages.keys():
        return
    ranks = {x["page"]:x for x in routes.get("joint",{}).get("pages",[]) if x["page"] in pages}
    audit["before"] = list(current)
    texts = {p:page_text(part) for p,part in pages.items()}

    def choose(branch, reason, targets, requests):
        if set(targets)==set(current):
            return
        evidence = [s for p,q in zip(targets,requests,strict=True)
                    for s in _select(pages[p], q, formula=branch=="formula") if s.text]
        if {s.page for s in evidence} != set(targets):
            return
        audit.update(branch=branch,selected=targets)
        return reason,evidence

    labels = _example_pages(pages)
    if parts := split_question(question):
        if match := _paired(encoder, pages, texts, labels, question, parts, current, ranks, audit):
            reason,targets=match
            return choose("pair", reason, targets, parts)
        return
    if _attribute_missing(question, [r["text"] for r in rows]):
        return choose("specificity", "Requested attribute absent from chapter", [], [])
    if winner := _example_role(question,pages,texts,labels):
        return choose("formula","Example statement or worked result",[winner],[question])
    if winner := _formula_page(pages,question,topic,labels,ranks,current):
        return choose("formula","Formula operands and requested role",[winner],[question])
    if winner := _semantic_page(question,topic,current,ranks,texts):
        return choose("semantic","Question, topic and passage evidence",[winner],[question])
