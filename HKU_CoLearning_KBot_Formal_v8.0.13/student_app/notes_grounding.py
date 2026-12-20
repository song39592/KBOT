"""Page-level retrieval for Notes V10. Scoring text never replaces a source excerpt."""
from collections import defaultdict
from pathlib import Path
import re
import unicodedata

from common.notes_evidence import words
from common.quiz_parser import clean_text
from student_app.notes_pairs import Segment, example_numbers


def page_index(rows):
    pages = defaultdict(list)
    for r in rows:
        pages[r['document_id'], r['page']].append(r)
    return pages


def kind(row):
    return 'math' if row['text'].startswith('[MATH]') else 'ocr' if row['text'].startswith('[OCR]') else 'body'


def normalize(text):
    s = unicodedata.normalize("NFKC", text)
    s = re.sub(r"(?i)\[(?:OCR|MATH)\]|[◼▪➢◆•]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def page_text(page):
    body = ' '.join(normalize(r['text']) for r in page if kind(r) == 'body')
    aux = ' '.join(normalize(r['text']) for r in page if kind(r) == 'ocr')
    if not body and not aux:
        return ' '.join(normalize(r['text']) for r in page)[:900]
    return (body[:950] + ' ' + aux[:200]).strip()


def query_text(question, topic):
    return f"{topic}. {question}" if topic and topic.casefold() not in question.casefold() else question


class PageScorer:
    """A single CPU reranker per BGE encoder. No model or code downloads at runtime."""
    def __init__(self, path):
        from transformers import BertForSequenceClassification, BertTokenizerFast
        self.tokenizer = BertTokenizerFast.from_pretrained(str(path), local_files_only=True)
        self.model = BertForSequenceClassification.from_pretrained(
            str(path), local_files_only=True, use_safetensors=True).eval()

    def scores(self, query, texts):
        import torch
        result = [0.] * len(texts)
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        with torch.inference_mode():
            for start in range(0, len(order), 8):
                batch = order[start:start + 8]
                tokens = self.tokenizer([query] * len(batch), [texts[i] for i in batch],
                                        truncation=True, padding=True, max_length=384, return_tensors="pt")
                values = self.model(**tokens).logits.flatten().tolist()
                for i, value in zip(batch, values, strict=True):
                    result[i] = value
        return result


_NUMBER = r"\d+(?:\.\d+)+"
_EX = re.compile(rf"\b(?:example|ex\.?)\s*({_NUMBER})\b", re.I)
_FRAC = re.compile(r"\\(?:d|t)?frac\s*\{\s*[-+]?\d+\s*\}\s*\{\s*\d+\s*\}|(?<!\w)\d+\s*/\s*\d+\b")
_MATRIX = re.compile(r"\\begin\{(?:[bpvV]?matrix|array)\}")
_RESULT = re.compile(r"=\s*[-+]?\d+(?:\.\d+)?\s*$")
_FRACTION = re.compile(r"\b(?:fractions?|ratios?|numerators?|denominators?)\b", re.I)
_FORECAST = re.compile(r"\b(?:forecasts?|forecasting|predictions?|predicted|predict)\b", re.I)
_SPLIT = re.compile(r",?\s+and\s+(?:then\s+|(?=(?:what|which|where|how|why|separately)\b))", re.I)


def _terms(text):
    return set(words(re.sub(r"\bnon[- ](?=\w)", "non", text, flags=re.I))) - {'example'}


def _examples(page):
    # Restrict to headings. References cited in the body may point elsewhere.
    names = set()
    for row in page:
        if kind(row) != "body":
            continue
        for line in row["text"].splitlines()[:4]:
            hit = _EX.match(line.strip())
            if hit:
                names.add(hit[1])
    return names


def _formulas(page, question):
    eq = [r for r in page if kind(r) == "math"]
    if _FRACTION.search(question):
        return [r for r in eq if _FRAC.search(r["text"])]
    if _FORECAST.search(question) and re.search(r"\b(?:step|ahead|predictions?|forecasts?)\b", question, re.I):
        return [r for r in eq if _RESULT.search(r["text"]) and
                re.search(r"[\[(]\s*\w+\s*\+\s*\d+\s*[\])]", normalize(r["text"]))]
    if re.search(r"\b(?:input\w*|targets?|outputs?|vectors?|matrix|matrices|dimensions?|shapes?)\b", question, re.I):
        return [r for r in eq if _MATRIX.search(r["text"])]
    return []


def _source(row):
    # Exactly the reference boundary used by common.notes_engine.
    text = clean_text(row["text"])[:850].removeprefix("[MATH] ").removeprefix("[OCR] ")
    return Segment(row["page"], text, key=row["id"])


def _evidence(page, question):
    """Promote the matching body and its support, keeping real reference ids."""
    terms = _terms(question)
    body = [r for r in page if kind(r) == 'body']
    math = _formulas(page, question)
    def utility(row):
        txt = row["text"]
        return (len(_terms(txt) & terms)
                + 2 * bool(re.search(r"\b(?:ans(?:wer)?|solution)\s*:", txt, re.I))
                + bool(re.search(r"\b(?:hence|therefore|because)\b", txt, re.I)))
    selected = sorted(body, key=utility, reverse=True)[:1 if math else 2]
    if math:
        selected.extend(math[:2])
    if not selected:
        selected = sorted(page, key=utility, reverse=True)[:1]
    return [_source(r) for r in sorted(selected, key=lambda r:r['position'])]


def _numbered_results(question, pages, labels):
    pair = example_numbers(question)
    single = _EX.search(question)
    numbers = pair or ([single[1]] if single else [])
    if not numbers or not (_FRACTION.search(question) or _FORECAST.search(question)):
        return
    choices = []
    for number in numbers:
        matched = [p for p in pages if labels[p] == {number}]
        results = [p for p in matched if _formulas(pages[p], question)]
        if len(results) != 1:
            return
        if len(numbers) == 1 and _SPLIT.search(question):
            left = _SPLIT.split(question, maxsplit=1)[0]
            other = [p for p in matched if p != results[0] and
                     len(_terms(left) & _terms(page_text(pages[p]))) >= 2 and
                     any(re.match(r"ANS(?:WER)?:", r["text"], re.I) for r in pages[p])]
            if len(other) != 1:
                return
            choices.extend(other)
        choices.extend(results)
    if len(set(choices)) == len(choices):
        return choices


def _scorer(encoder):
    with encoder.lock:
        if not hasattr(encoder, 'page_scorer'):
            try:
                encoder.page_scorer = PageScorer(Path(encoder.path).parent / 'ms-marco-MiniLM-L-6-v2')
            except (ImportError, OSError, ValueError, RuntimeError) as exc:
                from student_app.notes_experiment import ExperimentError
                raise ExperimentError("V10 requires the local MiniLM page model.") from exc
        return encoder.page_scorer


def _ordered(scores):
    return sorted(scores, key=scores.get, reverse=True)


def _rank(encoder, query, topic, pages, labels, initial, audit):
    texts = {p:page_text(rows) for p,rows in pages.items()}
    hinted = query_text(query, topic)
    dense = {}
    for q in dict.fromkeys((query, hinted)):
        dense[q] = dict(zip(texts, encoder.passage_scores(q, list(texts.values())), strict=True))
    plain, context = dense[query], dense[hinted]
    scope = set(_ordered(plain)[:6] + _ordered(context)[:6] + list(initial))
    numbers = example_numbers(query) or _EX.findall(query)
    if numbers:
        scope.update([p for p in pages if labels[p].intersection(numbers)][:16])
    scoped = [p for p in texts if p in scope]
    scorer = _scorer(encoder)
    with encoder.lock:
        cross = {q:dict(zip(scoped,scorer.scores(q,[texts[p] for p in scoped]),strict=True)) for q in dense}
    raw, guided = cross[query], cross[hinted]
    audit['pages'] = [dict(page=p, body=round(plain[p],4), topic=round(context[p],4),
                           pair=round(raw[p],3), guided=round(guided[p],3)) for p in _ordered(guided)]
    return texts, plain, context, raw, guided


def _complement(question, texts, scores, raw, plain, labels, mentioned, audit, encoder):
    """Require independent support for both subquestions before adding a page."""
    parts = _SPLIT.split(question, maxsplit=1)
    ranked = _ordered(raw)
    if len(parts) == 1:
        if re.search(r"\beach (?:for|of)\b", question, re.I):
            pair = _ordered(plain)[:2]
            if (len(pair)==2 and set(pair)==set(ranked[:2]) and min(raw[p] for p in pair)>0
                    and all(_terms(texts[p]) & _terms(question) - _terms(texts[o]) for p,o in (pair,pair[::-1]))):
                return pair
        return
    left, right = map(_terms, parts)
    if not (left - right and right):
        return
    # A named example scopes both parts. Otherwise use the union of the
    # strongest candidates for the entire question before scoring each part.
    pool = [p for p in scores if labels[p] == {mentioned}] if mentioned else list(dict.fromkeys(
        ranked[:4] + _ordered(scores)[:4] + _ordered(plain)[:4]))
    if len(pool)<2:
        return
    scorer = _scorer(encoder)
    with encoder.lock:
        pair_scores = [dict(zip(pool, scorer.scores(q, [texts[p] for p in pool]),strict=True)) for q in parts]
    a,b = (max(s, key=s.get) for s in pair_scores)
    x,y = pair_scores
    audit['parts'] = [dict(query=q, best=max(d,key=d.get),scores={str(p):round(d[p],2) for p in d})
                      for q,d in zip(parts,pair_scores)]
    if a == b:
        # A repeating banner can make one slide win both clauses. For a
        # preprocessing request, require a concrete operation, not the banner.
        if mentioned and re.search(r"\b(?:prepar\w*|pre-?process\w*)\b", parts[0], re.I):
            operations = [p for p in pool if p!=b and x[p] >= x[b]-1 and
                          re.search(r"\b(?:normaliz\w+|scal(?:ing|er)|reshap\w+|imput\w+|cleaning)\b",texts[p],re.I)]
            if len(operations)==1 and (right-left) & _terms(texts[b]) and y[b]-y[operations[0]]>2:
                return [operations[0],b]
        return
    # A short follow-up can reuse the key noun from the first clause.
    # Require an actual list of alternatives on the other page.
    if (re.match(r"which\b", parts[1], re.I) and (right & left) & _terms(texts[b]) and
            re.search(r"\b(?:choose|options?|choices?)\b", texts[b], re.I) and
            {a,b} == set(ranked[:2]) and min(raw[a],raw[b])>0 and x[a]-x[b]>.4 and y[b]-y[a]>.4):
        return [a,b]
    supports = (left - right) & _terms(texts[a]), (right - left) & _terms(texts[b])
    if not all(supports):
        return
    if x[a]-x[b] < .4 or y[b]-y[a] < .4:
        return
    if mentioned:
        if min(x[a],y[b]) > -4:
            return [a,b]
        return
    if max(raw[a],raw[b]) < -4:
        return
    if {a,b} <= set(ranked[:3]) and min(x[a],y[b]) >= -4:
        return [a,b]
    if (labels[a] & labels[b] and abs(a-b)==1 and max(scores[a],scores[b]) >= -4 and
            (min(x[a],y[b]) > -5 or ({a,b} == set(ranked[:2]) == set(_ordered(scores)[:2])
                                     and min(x[a]-x[b],y[b]-y[a]) > 3))):
        return [a,b]

def choose_pages(encoder, rows, question, topic, current, initial, protected, audit):
    """Each request uses a single chapter. Never pass labels or expected answers here."""
    grouped = page_index(rows)
    if len({doc for doc,_ in grouped}) != 1 or not grouped or any(not p for _,p in grouped):
        return
    pages = {p:part for (_,p),part in grouped.items()}
    if not set(current) <= pages.keys():
        return
    labels = {p:_examples(rows) for p,rows in pages.items()}

    def promote(reason, targets):
        evidence = [s for p in targets for s in _evidence(pages[p], question) if s.text]
        if {s.page for s in evidence} == set(targets):
            return reason, evidence

    if resolved := _numbered_results(question, pages, labels):
        return promote('Example result and formula', resolved)
    if any(_formulas(pages[p],question) for p in current) and (protected or len(current)==1):
        return promote('Same-page formula', current)
    if (protected and not _SPLIT.search(question)) or example_numbers(question):
        return
    if not current:
        # Do not rescue unsupported answers using model scores alone.
        acronym = re.findall(r"\b[A-Z]{3,}\b", question)
        expansion = ''.join(w[0] for w in topic.split() if w).upper()
        hits = [p for p in pages if expansion in acronym and topic.lower() in page_text(pages[p]).lower()
                and (_terms(question)-_terms(topic)) & _terms(page_text(pages[p]))]
        if len(hits)==1:
            return promote('Unique expanded acronym and context',hits)
        return
    texts,plain,ctx,raw,guided = _rank(encoder,question,topic,pages,labels,initial,audit)
    single = _EX.search(question)
    mentioned = single[1] if single else None
    pair = _complement(question,texts,guided,raw,plain,labels,mentioned,audit,encoder)
    if pair and set(pair)!=set(current) and (not protected or set(current) & set(pair)):
        return promote('Complementary page evidence',pair)
    if protected:
        return
    if mentioned:
        anchored = [p for p in raw if labels[p]=={mentioned}]
        if not anchored or any(p in anchored for p in current):
            return
        winner = max(anchored,key=raw.get)
        if len(_terms(question)&_terms(texts[winner]))>=2 and raw[winner]>-3:
            return promote('Matching example heading and body',[winner])
        return
    best, topic_best = max(raw,key=raw.get),max(guided,key=guided.get)
    vector, topic_vector = max(plain,key=plain.get),max(ctx,key=ctx.get)
    if len(current)>1:
        if (best == topic_best == vector == topic_vector and best in current and
                (not _SPLIT.search(question) or len(_terms(_SPLIT.split(question)[-1]))<=1)
                and raw[best]>0 and
                all(raw[p] < raw[best]-5 for p in current if p!=best)):
            return promote('Single strongly supported page',[best])
        return
    prior, = current
    if (topic_best == topic_vector and prior!=topic_best and guided[topic_best]-guided[prior]>=1
            and guided[topic_best] > -9 and _terms(topic) & _terms(texts[topic_best])):
        return promote('Topic and page scores agree',[topic_best])
    if (best == vector and prior!=best and raw[best]-raw[prior]>=.8 and
            raw[best] > -6 and len(_terms(question)&_terms(texts[best]))>=2):
        return promote('Question and page scores agree',[best])
    if (best==topic_best and prior!=best and raw[best]>1 and raw[best]-raw[prior]>.5 and
            (raw[best]-raw[prior]>2 or ctx[best]>=ctx[prior]) and
            best in _ordered(plain)[:2] and len(_terms(question)&_terms(texts[best]))>=2):
        return promote('Relevance confirmed by two queries',[best])
    if prior!=topic_best and topic_best in _ordered(ctx)[:2] and guided[topic_best]-guided[prior]>1.5:
        if re.fullmatch(r'[a-zA-Z]{3,6}',topic) and re.search(r'\b'+re.escape(topic.upper())+r'\b',texts[topic_best]):
            return promote('Technical acronym in relevant body',[topic_best])



def check_specifics(rows, question, current, route):
    """V10.1: check a requested step, worked continuation or explicit constraint.

    Uses only the question, current page set and original source chunks.
    """
    if not current:
        return
    grouped = page_index(rows)
    if len({doc for doc, _ in grouped}) != 1:
        return
    pages = {p:page for (_,p),page in grouped.items()}
    if len(current) != 1 or current[0] not in pages:
        return
    p = current[0]
    title = _examples(pages[p])
    if re.search(r"\b(?:exact|specific|precise)\b", question, re.I):
        # If the named technology cannot be found, never answer a request for
        # its exact parameter from a passage mentioning only generic terms.
        names = re.findall(r"\b[A-Z][a-z]+[A-Z][a-zA-Z0-9]+\b", question)
        if any(not any(name.casefold() in r['text'].casefold() for r in rows) for name in names):
            return "Named subject missing from chapter", []
    if len(title) == 1:
        from student_app.notes_pages import _ORDINALS
        number = _EX.search(question)
        step = re.search(r"\b(" + "|".join(_ORDINALS) + r")\s+(output|element|step|term)\b", question, re.I)
        if step and number and number[1] in title:
            index = _ORDINALS.index(step[1].lower()) + 1
            pattern = rf"\b{step[2]}(?: of (?:element|step|term))?\s*#?{index}\s*[:=]\s*[-+\d.(]"
            answers = [r for pg in pages.values() if _examples(pg)==title
                       for r in pg if re.search(pattern, _source(r).text, re.I)]
            if len(answers)==1 and answers[0]['page']!=p:
                hit = _source(answers[0])
                match = re.search(pattern, hit.text, re.I)
                # Start searching for the next item *after* the matched
                # assignment, so "Output of element 2 =" stays intact.
                end = re.search(r"\s+(?=(?:input:|output of|element \d+ =))",
                                hit.text[match.end():], re.I)
                stop = match.end()+end.start() if end else len(hit.text)
                focus = hit.text[match.start():stop]
                return "Requested step within the same example", [Segment(hit.page, focus, key=hit.key)]
        if (re.search(r"\b(?:first|initial)\b", question, re.I) and
                re.search(r"\b(?:state|vector)\b", question, re.I)):
            prompt = page_text(pages[p])
            if len(re.findall(r"\b[a-z]\)\s+",prompt))>=2 and not re.search(r"\bans(?:wer)?:",prompt,re.I):
                parts = [re.sub(r"\s+", " ", v).strip() for v in re.split(r"\b[a-z]\)\s+",prompt)[1:]]
                worked = []
                for q,part in pages.items():
                    if q==p or _examples(part)!=title:
                        continue
                    text = page_text(part)
                    repeated = any(len(v)>35 and v[:36] in text and _terms(v)&_terms(question) for v in parts)
                    if (repeated and re.search(r"\bans(?:wer)?:",text,re.I)
                            and re.search(r"\(\s*0\s*\)|\binitial\b", text, re.I) and _formulas(part,question)):
                        worked.append(q)
                if len(worked)==1:
                    source = pages[worked[0]]
                    task = next((r for r in source if kind(r) == "body" and
                                 any(len(v)>35 and v[:36] in normalize(r["text"]) for v in parts)), None)
                    if task:
                        return "Repeated subproblem and worked vector", [
                            _source(task), _source(_formulas(source,question)[0])]
    if route.get('reason') == 'Weak secondary citation':
        # The shorter citation set must not lose two distinct requested concepts
        # when the removed passage also gives explicit numerical proportions.
        before = route.get('before_review', [])
        terms = _terms(question)
        def covered(q):
            return terms & _terms(page_text(pages[q]))
        others = [q for q in before if q!=p and q in pages and
                  len(covered(q) - covered(p))>=2 and len(covered(q))>=len(covered(p))
                  and len(re.findall(r"\d+(?:\.\d+)?\s*%",page_text(pages[q])))>=2]
        if len(others)==1:
            return "Numerical breakdown preserves requested terms", _evidence(pages[others[0]],question)
