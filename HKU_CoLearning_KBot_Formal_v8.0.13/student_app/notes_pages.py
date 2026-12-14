"""V9 reviews the evidence behind the V8-E citation set."""
import re
from collections import defaultdict

from common.notes_evidence import words
from common.quiz_parser import clean_text
from student_app.notes_pairs import Segment, example_index, example_numbers


def _terms(text):
    # Compare compounds across prose and code, e.g. non-linear and nonlinear.
    return set(words(re.sub(r"\bnon[- ](?=[a-z])", "non", text, flags=re.I))) - {"example"}


def _unique(options):
    options = list(options)
    if len({s.page for s in options}) == 1:
        return options[0]


def _example(question, number, rows):
    """An example ID alone cannot justify an unrelated answer."""
    answer = example_index(Segment(r["page"], r["text"], key=r["id"]) for r in rows).get(number)
    if not answer:
        return
    text = clean_text(answer.text)
    # A cut-off and 'cuts off' refer to the same action.
    def concepts(s):
        return _terms(re.sub(r"\bcuts?[\s-]+off\b", "cutoff", s, flags=re.I))

    symbols = set(re.findall(r"\b[b-z]\b|\b[A-Z]{2,}\b", question))
    if not symbols <= set(re.findall(r"\b[b-z]\b|\b[A-Z]{2,}\b", text)):
        return
    if len((concepts(question) & concepts(text)) | {s.lower() for s in symbols}) >= 2:
        return Segment(answer.page, text, key=answer.key)


_ORDINALS = "first second third fourth fifth sixth seventh eighth ninth tenth".split()


def _calculation(question, candidates):
    """Require an actual result, not merely an exercise containing the input."""
    m = re.search(r"\b(" + "|".join(_ORDINALS) + r")\s+(output|element|step|term)\b", question, re.I)
    if m:
        index = _ORDINALS.index(m[1].lower()) + 1
        pattern = rf"\b{m[2]}(?: of (?:element|step|term))?\s*#?{index}\s*[:=]"
    elif re.search(r"\b(?:final|resulting)\s+(?:output|sequence|vector)\b", question, re.I):
        pattern = r"\b(?:output|sequence|vector)\b[^.?!]{0,65}(?:is|=|:)\s*[\[(]\s*[-\d]"
    else:
        return
    number = re.search(r"\bexample\s+(\d+(?:\.\d+)+)\b", question, re.I)
    matches = []
    for s, cosine in candidates:
        labels = set(re.findall(r"\bexample\s+(\d+(?:\.\d+)+)\b", s.text, re.I))
        if number and labels and labels != {number[1]}:
            continue
        if cosine >= 0.55 and re.search(pattern, s.text, re.I):
            matches.append(s)
    return _unique(matches)


def _multipart(text):
    return len(re.findall(r"\b[a-z]\)\s+", text)) >= 2


def _body_match(question, candidates, primary, rows):
    """Prefer a substantial body match over a heading or a list of exercises."""
    query = _terms(question)
    body = _terms(primary.text.removeprefix(primary.heading))
    scores = dict(candidates)
    if primary not in scores:
        return
    if _multipart(primary.text) and re.search(r"\b(?:example|calculate|compute|find|solve)\b", question, re.I):
        # Find a repeated subtask followed by its own answer, even in a
        # separate chunk. A matching letter by itself is insufficient.
        solutions = []
        for s, cosine in candidates:
            task = s.text.removeprefix(s.heading).strip()
            if cosine < scores[primary] - 0.03 or not re.match(r"[a-z]\) ", task):
                continue
            prompt = next((p for p in re.split(r"(?=\b[a-z]\) )", primary.text) if p.startswith(task[:3])), "")
            shared = _terms(prompt) & _terms(task)
            if len(shared) < 4 or len(shared) < 0.75 * len(_terms(task)) or not shared & query:
                continue
            answers = [Segment(s.page, clean_text(r["text"])[:850], key=r["id"]) for r in rows
                       if r["page"] == s.page and re.match(r"ANS:\s*\S", r["text"], re.I)]
            if len(answers) == 1:
                identifiers = set(re.findall(r"\b[A-Za-z]*[A-Z][A-Za-z]*[A-Z][A-Za-z]*\b", question))
                if not identifiers.issubset(re.findall(r"\b\w+\b", task)):
                    continue
                solutions.append([s, answers[0]])
        if len(solutions) == 1:
            return "Answer to repeated task", solutions[0]
    if not (query & body) or _multipart(primary.text):
        hit = _unique(s for s, cos in candidates if cos >= max(0.60, scores[primary] - 0.03)
                      and not _multipart(s.text) and "?" not in s.text
                      and not re.search(r"\b[a-z]\)\s+", s.text)
                      and len(query & _terms(s.text.removeprefix(s.heading))) >= 2)
        if hit:
            return "Body over heading or prompt", [hit]
    # Look for a missing action and its objects together in the body.
    action = re.search(r"\bhow (?:do|does|can|should) .+?\b([a-z]+) the\b", question, re.I)
    if action and action[1].lower() in query - body:
        hit = _unique(s for s, cos in candidates if cos >= 0.60
                      and action[1].lower() in _terms(s.text.removeprefix(s.heading))
                      and len(query & _terms(s.text.removeprefix(s.heading))) >= 3)
        if hit:
            return "Action and objects", [hit]


_SERIES = re.compile(r"(?<![\d.])\d+(?:\s*,\s*\d+){3,}(?!\d|\.\d)")


def _worked_parts(question, rows, primary):
    """Link a numeric input or a cited subpart to an explicit worked answer.
    Match the repeated prompt, not just the distance between slides.
    """
    series = _SERIES.search(question)
    previous = re.search(r"\b([b-z])\)\s+[^?]+\?\s*ANS:", primary.text)
    if not series and not previous:
        return
    query = _terms(question)
    if not query & {"input", "target", "output"}:
        return
    groups = defaultdict(list)
    for r in rows:
        groups[r["page"]].append(Segment(r["page"], clean_text(r["text"])[:850], key=r["id"]))
    solutions = []
    for page, parts in groups.items():
        answers = [s for s in parts if re.match(r"ANS:\s*\d", s.text, re.I)]
        if len(answers) != 1:
            continue
        for s in parts:
            prompt = re.search(r"\b([a-z])\)\s+(.{25,})", s.text)
            if not prompt:
                continue
            prompt_terms = _terms(prompt[2])
            # Input/output tables may have only numbers in the answer chunk.
            if not {"input", "output"} <= prompt_terms:
                continue
            size = re.search(r"\b(\w+)[- ]step\b|\bwindow (?:of |size )?(\w+)", question.lower())
            if size and (n := size[1] or size[2]):
                names = "zero one two three four five six seven eight nine ten".split()
                if n in names:
                    n = str(names.index(n))
                if n.isdigit() and not re.search(rf"\bstep (?:of )?{n}\b", prompt[2], re.I):
                    continue
            if series:
                target = re.sub(r"\s", "", series[0])
                for task in groups.get(page - 1, []):
                    sequences = {re.sub(r"\s", "", seq) for seq in _SERIES.findall(task.text)}
                    if target in sequences and prompt[0] in task.text and len(prompt_terms & query) >= 2:
                        solutions.append([s, answers[0]])
            elif (previous and page + 1 == primary.page and ord(prompt[1]) + 1 == ord(previous[1])
                  and "step" in prompt_terms & query
                  and any(prompt[0] in task.text and previous[1] + ")" in task.text
                          for task in groups.get(page - 1, []))):
                solutions.append([s, answers[0], primary])
    if len(solutions) == 1:
        return solutions[0]


def _clauses(question, candidates, primary):
    """Look for two different requests with corroborating body text."""
    parts = re.split(r",?\s+and\s+(?:then\s+|(?=(?:why|how|which|what)\b))",
                     question, maxsplit=1, flags=re.I)
    if len(parts) != 2:
        return
    left, right = map(_terms, parts)
    first = _terms(primary.text)
    if not (left - right) & first:
        return
    choices = [(s, cos, _terms(s.text.removeprefix(s.heading))) for s, cos in candidates
               if s.page != primary.page and cos >= 0.55]
    if re.search(r"\band then\b", question, re.I):
        # A second action must add its own concept and share a subject.
        threshold = max(0.65, dict(candidates).get(primary, 0) - 0.04)
        second = _unique(s for s, cos, body in choices if cos >= threshold
                         and not _multipart(s.text)
                         and (right - first - left) & body and left & first & body)
        if second:
            return [primary, second]
    if re.search(r"\b(?:it|this|that)\b", parts[1], re.I) and len(left) >= 2:
        # A pronoun in the second request often refers to the first subject.
        second = _unique(s for s, cos, body in choices if cos >= 0.65 and left <= body
                         and len((right - left) & _terms(s.text)) >= 2)
        if second:
            return [primary, second]
    # A generic follow-up asking which options are available can repeat the
    # noun. Require examples of options AND a separate explanatory passage.
    if re.match(r"which\b", parts[1], re.I) and left & right:
        options = _unique(s for s, cos, body in choices if cos >= 0.60 and left & right & body
                          and re.search(r"\b(?:choose|options?|choices?)\b", s.text, re.I))
        if options:
            explanation = _unique(s for s, _, body in choices if s.page != options.page
                                  and left & right & body and len((left - right) & body) >= 2
                                  and (left - right) & body & _terms(options.text))
            if explanation:
                return [explanation, options]


def review(question, rows, trace):
    """Return a reason and verifiable segments, or keep the entire previous answer."""
    chunks = trace["search"]["results"]

    def segment(d):
        c = chunks[d["ref"] - 1]
        return Segment(c["page"], d["text"], d["ref"], c["section"], c["chunk_id"])

    current = [segment(d) for d in trace.get("sentences", [])]
    if not current or example_numbers(question):
        return
    primary = current[0]
    cited = {s.page for s in current}
    candidates = [(segment(d), d["passage_cosine"]) for d in trace["decisions"]
                  if d.get("initial_gate") == "Eligible" and d.get("passage_cosine") is not None]
    scores = dict(candidates)
    numbers = re.findall(r"\bexample\s+(\d+(?:\.\d+)+)\b", question, re.I)
    if len(numbers) > 1 or re.search(r"\bexamples\s+\d", question, re.I):
        return
    if numbers:
        answer = _example(question, numbers[0], rows)
        if answer:
            if cited != {answer.page}:
                return "Verified example answer", [answer]
            return
    if step := _calculation(question, candidates):
        if step.page != primary.page:
            return "Explicit calculation step", [step]
    if worked := _worked_parts(question, rows, primary):
        return "Matched worked subparts", worked
    if numbers:
        return
    hints = set(trace["search"]["topic_audit"].get("terms", []))
    ordinal = re.search(r"\b(" + "|".join(_ORDINALS) + r") (?:\w+ )?example\b", question.lower())
    if ordinal and len(hints) >= 2:
        index = example_index(Segment(r["page"], r["text"], key=r["id"]) for r in rows)
        position = _ORDINALS.index(ordinal[1]) + 1
        keys = {s.key for num, s in index.items() if num.rsplit(".", 1)[-1] == str(position)}
        hit = _unique(s for s, cos in candidates if cos >= 0.55 and s.text.startswith("ANS:")
                      and s.key in keys and hints <= _terms(s.text) and len(_terms(question) & _terms(s.text)) >= 2)
        if hit and hit.page not in cited:
            return "Topic and example body", [hit]
    if pair := _clauses(question, candidates, primary):
        if {s.page for s in pair} != cited:
            return "Complementary requests", pair
    if len(cited) == 2:
        # A comparison that explicitly gives both sides on one page needs no
        # extra definition page. Keep multi-part requests and paired definitions.
        if re.search(r"\bdifferences? between\b", question, re.I):
            direct = _unique(s for s in current if _terms(question) <= _terms(s.text)
                             and re.search(r"\b(?:differs?|unlike|whereas|in contrast)\b", s.text, re.I))
            if direct:
                return "Explicit comparison", [direct]
        if trace["routes"]["applied"] or len(current) != 2:
            return
        secondary = current[1]
        if primary not in scores or secondary not in scores:
            return
        # Protect definitions of separate concepts and coordinated requests.
        if re.search(r"\b(?:respectively|versus|compare|differ|differences?|between .+ and|each for|both)\b"
                     r"|\band\s+(?:then|what|why|which|identify|explain|how (?:do|does|is|are|can))\b"
                     r"|,\s+and\s+how\b", question, re.I):
            return
        if scores[primary] >= 0.60 and scores[primary] - scores[secondary] >= 0.03:
            return "Weak secondary citation", [primary]
    if len(cited) != 1 or trace["routes"]["applied"]:
        return
    # A section heading can contain every acronym without answering the
    # question. Only promote a unique in-pool text with independent body support.
    names = set(re.findall(r"\b[A-Z]{2,}\b", question))
    ordinary = _terms(question) - {n.lower() for n in names}
    if names and len(hints) >= 2 and not ordinary & _terms(primary.text.removeprefix(primary.heading)):
        pool = {p["chunk_id"] for p in trace["search"]["pool"]}
        matches = []
        for r in rows:
            if r["id"] not in pool:
                continue
            excerpt = clean_text(r["text"])[:850]
            body = _terms(excerpt.removeprefix(r["section_label"]))
            if hints <= body and ordinary & body and names <= set(re.findall(r"\b[A-Z]{2,}\b", excerpt)):
                matches.append(Segment(r["page"], excerpt, key=r["id"]))
        if (hit := _unique(matches)) and hit.page != primary.page:
            return "Corroborated topic in retrieval pool", [hit]
    if match := _body_match(question, candidates, primary, rows):
        return match
    # Symbolic parameters distinguish the general rule from numeric examples.
    variable = re.search(r"\b([a-z]{3,}) ([b-z])\b", question)
    if variable and question.lower().startswith("why "):
        phrase = variable[0]
        if phrase not in primary.text:
            hit = _unique(s for s, cos in candidates if cos >= max(0.55, scores.get(primary, 0) - 0.05)
                          and re.search(rf"\b{phrase}\b", s.text) and len(_terms(question) & _terms(s.text)) >= 3)
            if hit:
                return "Symbolic parameter", [hit]
    # Preserve hyphenated technical terms, including ones made of stop words.
    for term in re.findall(r"\b[a-z]+(?:-[a-z]+)+\b", question, re.I):
        if term.lower() not in primary.text.lower():
            hit = _unique(s for s, cos in candidates if cos >= 0.60 and term.lower() in s.text.lower()
                          and cos >= scores.get(primary, 0) - 0.05)
            if hit:
                return "Exact compound", [hit]
    if re.search(r"\b(?:stages|steps|phases)\b", question, re.I):
        overview = _unique(s for s, cos in candidates if cos >= scores.get(primary, 0) - 0.03
                           and s.text.count("•") >= max(4, primary.text.count("•") + 2)
                           and _terms(primary.text) & _terms(question) <= _terms(s.text))
        if overview:
            return "More complete procedure", [overview]
