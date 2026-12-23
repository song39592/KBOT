"""English question stems for explicit relationships in one source passage.

A missing pattern means "try another fact". Never substitute a heading for a
missing subject. Answer spans remain separate from the learner-facing text.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .quiz_parser import clean_text, has_slide_artifact

BULLETS = "•●➢❑◆▪■◼⬛"
_COUNTS = {2: "two", 3: "three", 4: "four"}
_GENERIC = re.compile(
    r"^(?:(?:a|an|the)\s+)?(?:it|they|he|she|we|you|one|this|that|these|those|there|"
    r"(?:simplest|easiest|best|first|other|similar|following|selected|basic|main)?\s*"
    r"(?:way|method|point|step|approach|item|example|solution|concept|case|thing|algorithm)|"
    r"introduction|overview|summary|contents|ref(?:erences?)?|input output|"
    r"(?:step|example|method|figure|table|appendix|part|solution|section)\s+(?:\d+(?:\.\d+)*|[a-z]))$", re.I,
)
_META = re.compile(
    r"\b(?:course[- ]notes?|lecture notes?|course vocabulary|selected (?:point|item|concept)|"
    r"(?:points?|details?) about|(?:the |this |previous )slide|(?:section|chapter|step)\s+\d+|"
    r"explain the item|how would you describe the (?:simplest|easiest) way)\b", re.I,
)
_BAD_START = re.compile(
    r"^(?:\d|since\b|suppose\b|because\b|from (?:the )?(?:previous|this)\b|"
    r"if\b|when\b|while\b|hence\b|therefore\b|for\b|by\b|to\b|then\b|"
    r"(?:introduction to|overview of|summary of|chapter|lecture|slide|tells that|no diagonal)\b)", re.I,
)


def clean_fact(value: object) -> str:
    text = clean_text(value).lstrip(BULLETS + " –-")
    # A numbered subheading sometimes runs into the start of the sentence.
    # Require a new determiner after the heading, not merely a leading number.
    text = re.sub(
        r"^\d+(?:\.\d+)+\.?\s+(?:The )?(.{2,45}?) (?:algorithm|method|model|process)\s+"
        r"(?=(?:The|An|A)\s|\1\s)", "", text, flags=re.I,
    )
    text = re.sub(r"^(?:Solution|Answer):\s*", "", text, flags=re.I).lstrip(BULLETS + " ")
    # Some extracts end mid-word. Keep the complete relation and leave
    # the damaged purpose out of the question and explanation.
    text = re.sub(r"\s+to (?:obtain|fit) an? [A-Z]{2,10} mode\.?$", "", text)
    return text.strip()


def usable_concept(value: str) -> bool:
    return bool(
        value and re.search(r"[a-z]", value, re.I) and len(value.split()) <= 12
        and not (_GENERIC.fullmatch(value) or _BAD_START.search(value) or _META.search(value))
        and not re.search(rf"[{BULLETS}:;?!|=]|(?:\b(?:is|are|of|in|and|or|to|the|a|an))$", value, re.I)
        and not has_slide_artifact(value)
    )


def vague_question(question: str) -> bool:
    return bool(
        _META.search(question) or re.search(rf"[{BULLETS}]|\b\d+\.\s+[A-Z]{{2,}}", question)
        or re.fullmatch(r"(?:what (?:is|are)|how would you describe|can you explain|"
                        r"which statement (?:correctly|best) describes)\s+(?:the )?"
                        r"(?:it|this|that|simplest way|method|solution|step \d+)\?", question, re.I)
    )


def matching_instruction(category: str = "", descriptions: list[str] | None = None) -> str:
    if re.search(r"\b(?:components?|parts?|subsystems?)\b", category, re.I):
        if descriptions and all(re.match(
            r"^(?:to |used (?:to|for) |[a-z]+(?:s|ing)\s+)", d, re.I
        ) for d in descriptions):
            return "Match each component with its function."
        return "Match each component with its description."
    if re.search(r"\b(?:example|examples|applications?|inputs?|outputs?|steps?|roles?)\b", category, re.I):
        return "Match each item with its description."
    return "Match each term with its definition."


def article_lower(text: str) -> str:
    return re.sub(r"^(A|An|The) ", lambda m: m[0].lower(), text)


_VERBS = (
    r"is|are|was|were|means?|refers? to|can|has|have|must|works? by|operates? by|"
    r"describes?|provides?|uses?|allows?|enables?|requires?|measures?|converts?|"
    r"consists? of|depends? on|combines?|contains?|comprises?|includes?|"
    r"detects?|determines?|represents?|calculates?|estimates?|produces?|"
    r"generates?|causes?|emits?|transmits?|receives?|stores?|records?|controls?"
)
_RELATION = re.compile(rf"^([^:;,!?]{{2,82}}?)\s+({_VERBS})\s+(.+)$", re.I)


def fact_subject(text: str) -> str:
    match = _RELATION.match(clean_fact(text))
    return match[1] if match and usable_concept(match[1]) and not match[1].lower().startswith("use as ") else ""


@dataclass(frozen=True)
class FactPrompt:
    question: str
    points: tuple[str, ...]
    subject: str


def _items(text: str) -> tuple[str, ...]:
    # Only a closed enumeration, never the first few items of an open list.
    if not re.search(r"\band\b", text, re.I) or re.search(
        r"\b(?:etc|including|such as|for example|among others|or)\b|e\.g\.|[;:()]", text, re.I
    ):
        return ()
    values = tuple(s.strip() for s in re.split(r",?\s+and\s+|,\s+", text, flags=re.I))
    if len(values) not in _COUNTS or len({s.casefold() for s in values}) != len(values):
        return ()
    if not all(re.search("[a-zA-Z]", s) and 1 <= len(s.split()) <= 8 for s in values):
        return ()
    return values


def _parallel_models(text: str) -> FactPrompt | None:
    """Recover the task from a separate-model relation and its labelled diagram."""
    match = re.match(
        r"^(?:the (?:simplest|easiest) (?:way|approach) is to )?"
        r"((?:employ|use|fit|build) (?:different|separate) models for (?:different|individual) "
        r"(variables|series))\b", text, re.I,
    )
    if not match:
        return None
    # Do not infer a joint model from the section title, or turn box labels
    # (Input / Output) into additional rubric points.
    paths = re.findall(r"\bModel for (?:variable|series) (\d+)\s+([A-Z]{2,8})\s+Input\s+Output\b", text)
    if len(paths) == 2 and len({n for n, _ in paths}) == 2 and all(t == "AR" for _, t in paths):
        question = "I need to forecast two time series. How can I do that with univariate AR models?"
        return FactPrompt(question, (match[1],), "AR models")
    return FactPrompt(f"How could you model several {match[2].lower()} without fitting a joint model?",
                      (match[1],), match[2])


def fact_prompt(value: str) -> FactPrompt | None:
    text = clean_fact(value).rstrip(" .")
    if (not text or has_slide_artifact(text) or "?" in text
            or re.search(r"\b(?:from wiki|doi:|references|see slide)\b|(?:\b\w\s+){4,}\w\b", text, re.I)):
        return None
    models = _parallel_models(text)
    if models:
        return models
    # Keep the condition as a given, without making it part of the noun phrase.
    cond = re.match(rf"^(If|When)\s+([^,;]+),\s*[{BULLETS}]?\s*(.+)$", text, re.I)
    if cond and usable_concept(cond[2]):
        condition = re.sub(r"\bfuture price drop$", "futures price drops", cond[2], flags=re.I)
        clause = re.match(r"^(.{2,55}?) (?:has to|have to|must) (.+)$", cond[3], re.I)
        if clause and usable_concept(clause[1]):
            return FactPrompt(f"{cond[1].capitalize()} {condition}, what must {article_lower(clause[1])} do?",
                              (clause[2],), clause[1])
        change = re.fullmatch(
            r"(.{2,55}?) ((?:increases?|decreases?|rises?|falls?|doubles?|halves?)(?: .+)?)", cond[3], re.I
        )
        if change and usable_concept(change[1]):
            return FactPrompt(f"What happens to {article_lower(change[1])} {cond[1].lower()} {condition}?",
                              (change[2],), change[1])
    properties = re.fullmatch(rf"(.{{2,55}}?) (?:has|have)\s+([{BULLETS}].+)", text, re.I)
    if properties and usable_concept(properties[1]):
        items = tuple(s.strip() for s in re.split(rf"[{BULLETS}]", properties[2])[1:])
        if (len(items) in _COUNTS and len(set(s.casefold() for s in items)) == len(items)
                and all(usable_concept(s) and len(s.split()) <= 6 for s in items)):
            return FactPrompt(f"What {_COUNTS[len(items)]} properties characterise {article_lower(properties[1])}?",
                              items, properties[1])
    if re.search(rf"[{BULLETS}]", text):
        return None
    match = _RELATION.match(text)
    if not match or not fact_subject(text) or re.search(r"\b(?:and|for|of|by|as|to|with)$", text, re.I):
        return None
    subject, verb, obj = article_lower(match[1]), match[2].lower(), match[3]
    aux = "does" if verb.split()[0].endswith("s") else "do"
    base = verb.split()[0].removesuffix("s")
    question = ""
    points = (text + ".",)

    if verb in {"is", "are", "was", "were"}:
        reason = re.match(r"(.+?) because (.+)$", obj, re.I)
        if reason:
            question = f"Why {verb} {subject} {reason[1]}?"
            points = (reason[2],)
        elif re.match(r"^(?:directly |inversely )?proportional to ", obj, re.I):
            target = re.split(r"proportional to ", obj, flags=re.I)[1]
            if usable_concept(target):
                question = f"How {'does' if verb in {'is', 'was'} else 'do'} {subject} vary with {target}?"
        elif re.match(r"^[a-z]+ed\b.{0,45} (?:by|using) ", obj, re.I):
            process = re.split(r" (?:by|using) ", obj, maxsplit=1, flags=re.I)[0]
            question = f"How {verb} {subject} {process}?"
        elif re.match(r"^(?:a|an|the|defined as)\s", obj, re.I):
            question = f"What {verb} {subject}?"
        elif re.match(r"^(?:used|designed) (?:to|for)\s", obj, re.I):
            question = f"What {verb} {subject} used for?"
        elif re.match(r"^[a-z]+ed (?:at|in|on) ", obj, re.I):
            question = f"Where {verb} {subject} {obj.split()[0]}?"
    elif verb in {"means", "mean", "refers to", "refer to"}:
        question = f"What {aux} {subject} {base}{' to' if base == 'refer' else ''}?"
    elif base in {"combine", "consist", "include", "contain", "comprise"}:
        items_text, _, purpose = obj.partition(" to ")
        items = _items(items_text)
        if items:
            points = items
            count = _COUNTS[len(items)]
            if base == "combine":
                goal = f" to {purpose}" if purpose else ""
                question = f"Which {count} techniques {aux} {subject} combine{goal}?"
            elif base in {"consist", "comprise"}:
                question = f"Which {count} components make up {subject}?"
            else:
                question = f"Which {count} items {aux} {subject} {base}?"
        elif base == "consist":
            question = f"What {aux} {subject} consist of?"
    elif verb == "can" and re.match(r"^be used (?:to|for)\s", obj, re.I):
        target = re.match(r"be used to (fit|predict|estimate|measure|detect) (.+)$", obj, re.I)
        if target:
            kind = re.fullmatch(r"(.+) (models|signals|variables)", target[2], re.I)
            items = _items(kind[1]) if kind else ()
            if items:
                points = items
                question = f"Which {_COUNTS[len(items)]} types of {kind[2]} can {subject} {target[1]}?"
            else:
                question = f"What can {subject} {target[1]}?"
        else:
            question = f"What can {subject} be used for?"
    elif base == "convert" and re.search(r" (?:to|into) ", obj):
        question = f"What input {aux} {subject} convert, and what is the output?"
    elif base == "depend":
        question = f"What {aux} {subject} depend on?"
    elif base in {"work", "operate"}:
        question = f"How {aux} {subject} {base}?"
        points = (obj,)
    elif base == "use" and " to " in obj:
        tool, _, goal = obj.partition(" to ")
        question = f"What {aux} {subject} use to {goal}?"
        points = (tool,)
    elif verb not in {"has", "have", "can", "must"} and base not in {"convert", "allow", "enable"}:
        question = f"What {aux} {subject} {base}?"
        points = (obj,)
    return FactPrompt(question, points, subject) if question else None
