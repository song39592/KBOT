from __future__ import annotations

import hashlib
import json
import math
import random
import re
from typing import Any

from .json_recovery import StructuredOutputError, coerce_bool, parse_json_like
from .mcq_answers import correct_indices


class QuizValidationError(ValueError):
    pass


def clean_text(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


# These square bullets and undecodable glyphs in extracted slides must
# never become part of a student question. Leave mathematical letters intact.
_SLIDE_ARTIFACT = re.compile(
    r"[■▪◼⬛\ufffd\ue000-\uf8ff]"
    r"|(?:^|[.!?]\s+)Column\s+\d+\s*:"
    r"|^Which statement correctly describes\s+(?:Hence,?\s+)?one\s*\?$",
    re.I,
)


# Detached superscript references in flattened slides, including cached facts.
# Keep dates, equations, version numbers and quantities such as "equals 2".
_FOOTNOTE = re.compile(
    r"\b(?:systems|devices|sensors|technologies|components|techniques|methods|applications)"
    r"\s+[1-9]\d?[.]?$", re.I,
)


def has_slide_artifact(value: object) -> bool:
    text = clean_text(value)
    return bool(_SLIDE_ARTIFACT.search(text) or _FOOTNOTE.search(text))


def quiz_has_slide_artifact(quiz: dict[str, Any]) -> bool:
    fields = [quiz.get("question"), quiz.get("explanation")]
    for key in ("options", "left", "right"):
        fields.extend(quiz.get(key) or [])
    return any(has_slide_artifact(value) for value in fields)


def option_identity(value: object) -> str:
    return re.sub(r"[\s.!?;,:]+$", "", clean_text(value).casefold())


MCQ_LETTERS = "ABCDE"


def valid_mcq_options(options: object) -> bool:
    if not isinstance(options, list) or len(options) != len(MCQ_LETTERS):
        return False
    identities = {option_identity(value) for value in options if isinstance(value, str)}
    return "" not in identities and len(identities) == len(MCQ_LETTERS)


def skip_key(quiz: dict[str, Any]) -> str:
    """Identify the visible question even if its database ID or option order changes."""
    parts = [quiz.get("type"), option_identity(quiz.get("question"))]
    if quiz.get("type") == "matching":
        parts.extend(sorted(option_identity(item) for item in quiz.get("left", [])))
    return "skip-" + hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _true_false_index(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number not in {0.0, 1.0}:
        return None
    return int(number)


def canonical_type(value: object) -> str:
    raw = clean_text(value).casefold().replace("-", "_").replace(" ", "_")
    aliases = {
        "tf": "true_false", "truefalse": "true_false", "true_or_false": "true_false", "true/false": "true_false",
        "multiple_choice": "mcq", "multiplechoice": "mcq", "mcq_two": "mcq", "mcq_four": "mcq",
        "fill": "fill_blank", "fillblank": "fill_blank", "fill_in_the_blank": "fill_blank",
        "short": "short_answer", "shortanswer": "short_answer",
    }
    return aliases.get(raw, "mcq" if raw.startswith("mcq") else raw)


def _first(payload: dict[str, Any], *keys: str, default: Any = None) -> Any:
    lowered = {str(key).casefold(): value for key, value in payload.items()}
    for key in keys:
        if key in payload:
            return payload[key]
        if key.casefold() in lowered:
            return lowered[key.casefold()]
    return default


def _list(value: Any) -> list[Any]:
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, dict):
        return list(value.values())
    if isinstance(value, str) and value.strip():
        try:
            parsed = parse_json_like(value)
            if isinstance(parsed, list):
                return parsed
        except StructuredOutputError:
            pass
        return [part.strip() for part in re.split(r"\n|;|\|", value) if part.strip()]
    return []


def _index(value: Any, options: list[str], *, explicitly_zero_based: bool = False) -> int | None:
    if isinstance(value, bool):
        return int(value)
    # Numeric zero is a valid first-option index, not an absent value.
    raw = clean_text(str(value)) if value is not None else ""
    if not raw:
        return None
    if len(raw) == 1 and raw.upper() in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        result = ord(raw.upper()) - ord("A")
        return result if 0 <= result < len(options) else None
    try:
        number = int(float(raw))
        if explicitly_zero_based and 0 <= number < len(options):
            return number
        if number == 0:
            return 0
        if 1 <= number <= len(options):
            return number - 1
    except ValueError:
        pass
    normalized = raw.casefold()
    return next((index for index, option in enumerate(options) if clean_text(option).casefold() == normalized), None)


def _pair(item: Any) -> tuple[str, str] | None:
    if isinstance(item, (list, tuple)) and len(item) >= 2:
        left, right = clean_text(item[0]), clean_text(item[1])
        return (left, right) if left and right else None
    if not isinstance(item, dict):
        return None
    left = _first(item, "term", "left", "l", "concept", "key", "item", "a")
    right = _first(item, "definition", "right", "r", "meaning", "value", "answer", "match", "b")
    left, right = clean_text(left), clean_text(right)
    return (left, right) if left and right else None


def salvage_pairs(raw: str) -> list[tuple[str, str]]:
    output: list[tuple[str, str]] = []
    patterns = [
        r'"(?:term|left|l|concept)"\s*:\s*"([^"]+)"\s*,\s*"(?:definition|right|r|meaning)"\s*:\s*"([^"]+)"',
        r'\[\s*"([^"]{2,80})"\s*,\s*"([^"]{5,400})"(?:\s*,\s*"[^"]*")?\s*\]',
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, str(raw or ""), re.IGNORECASE):
            pair = (clean_text(match.group(1)), clean_text(match.group(2)))
            if all(pair) and pair not in output:
                output.append(pair)
    return output


def matching_pairs(payload: dict[str, Any], raw: str = "") -> list[tuple[str, str]]:
    pair_value = _first(payload, "p", "pairs", "matching_pairs", "matches")
    if isinstance(pair_value, dict):
        direct = [(clean_text(left), clean_text(right)) for left, right in pair_value.items() if clean_text(left) and clean_text(right)]
        if direct:
            return direct
    direct = [pair for item in _list(pair_value) if (pair := _pair(item))]
    if direct:
        return direct

    left = [clean_text(item) for item in _list(_first(payload, "left", "l", "terms", "concepts")) if clean_text(item)]
    right = [clean_text(item) for item in _list(_first(payload, "right", "r", "definitions", "meanings")) if clean_text(item)]
    if left and right:
        mapping_value = _first(payload, "correct_mapping", "mapping", "answer", "correct", default=None)
        if isinstance(mapping_value, dict):
            mapping = [mapping_value.get(str(index), mapping_value.get(str(index + 1), mapping_value.get(term))) for index, term in enumerate(left)]
        else:
            mapping = _list(mapping_value)
        if mapping and len(mapping) >= len(left):
            numeric: list[int] = []
            for item in mapping[: len(left)]:
                try:
                    numeric.append(int(float(str(item))))
                except ValueError:
                    numeric = []
                    break
            one_based = bool(numeric) and 0 not in numeric and all(1 <= item <= len(right) for item in numeric)
            output: list[tuple[str, str]] = []
            for position, term in enumerate(left):
                item = mapping[position]
                if isinstance(item, dict):
                    item = _first(item, "right", "r", "index", "answer", "definition")
                mapped = int(float(str(item))) - 1 if one_based else _index(item, right, explicitly_zero_based=True)
                if mapped is not None and 0 <= mapped < len(right):
                    output.append((term, right[mapped]))
            if len(output) >= 2:
                return output
        if len(left) == len(right):
            return list(zip(left, right))
    return salvage_pairs(raw)


def normalize_quiz(raw: str | dict[str, Any] | list[Any], expected_type: str, shuffle_seed: str = "") -> dict[str, Any]:
    expected = canonical_type(expected_type)
    payload = parse_json_like(raw) if isinstance(raw, str) else raw
    if isinstance(payload, list) and expected == "matching":
        payload = {"pairs": payload}
    if not isinstance(payload, dict):
        raise QuizValidationError("Quiz output must be a JSON object.")
    nested = _first(payload, "quiz", "data")
    if isinstance(nested, dict) and (_first(nested, "question", "pairs", "p", "left") is not None):
        payload = nested
    actual = canonical_type(_first(payload, "type", "question_type", default=expected))
    if actual and actual != expected:
        raise QuizValidationError("Quiz type does not match the requested task.")
    question = clean_text(_first(payload, "question", "q", "prompt"))
    explanation = clean_text(_first(payload, "explanation", "reason", "feedback", "rationale"))

    if expected == "true_false":
        options = ["True", "False"]
        index_keys = {"correct_index", "answer_index"}
        answer_keys = {"correct_answer", "answer", "correct", "value", "is_true"}
        payload_keys = {str(key).casefold() for key in payload}
        if payload_keys & index_keys:
            correct = _true_false_index(_first(payload, "correct_index", "answer_index"))
            if correct is None:
                raise QuizValidationError("True/False output needs a valid True or False index.")
        elif payload_keys & answer_keys:
            answer = _first(payload, "correct_answer", "answer", "correct", "value", "is_true")
            normalized_answer = clean_text(answer).casefold()
            valid_answers = {"true", "yes", "y", "1", "correct", "false", "no", "n", "0", "incorrect"}
            if isinstance(answer, (int, float)) and not isinstance(answer, bool) and answer not in {0, 1}:
                raise QuizValidationError("True/False output needs a valid answer key.")
            if not isinstance(answer, (bool, int, float)) and normalized_answer not in valid_answers:
                raise QuizValidationError("True/False output needs a valid answer key.")
            parsed_bool = coerce_bool(answer, default=False)
            correct = 0 if parsed_bool else 1
        else:
            raise QuizValidationError("True/False output needs an explicit answer key.")
        if not question or correct not in {0, 1}:
            raise QuizValidationError("True/False output is incomplete.")
        return {"type": expected, "question": question, "options": options, "correct_index": correct, "explanation": explanation}

    if expected == "mcq":
        options = [clean_text(item) for item in _list(_first(payload, "options", "choices", "answers", "items"))]
        if not valid_mcq_options(options):
            raise QuizValidationError("MCQ must contain exactly five distinct options (A–E).")
        if "correct_indices" in payload:
            try:
                indices = correct_indices({"options": options, "correct_indices": payload["correct_indices"]})
            except ValueError as exc:
                raise QuizValidationError(str(exc)) from exc
            if not question:
                raise QuizValidationError("MCQ output is incomplete.")
            return {"type": expected, "question": question, "options": options, "correct_indices": indices, "explanation": explanation}
        has_correct_index = any(str(key).casefold() == "correct_index" for key in payload)
        correct = _index(_first(payload, "correct_index", "answer_index", "correct", "correct_answer", "answer"), options, explicitly_zero_based=has_correct_index)
        if not question or correct is None:
            raise QuizValidationError("MCQ output is incomplete.")
        return {"type": expected, "question": question, "options": options, "correct_index": correct, "explanation": explanation}

    if expected == "matching":
        pairs = matching_pairs(payload, raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False))
        unique: list[tuple[str, str]] = []
        seen_terms: set[str] = set()
        seen_definitions: set[str] = set()
        for term, definition in pairs:
            if term.casefold() in seen_terms or definition.casefold() in seen_definitions:
                continue
            if len(term.split()) > 9 or len(term) > 90 or len(definition) < 5:
                continue
            unique.append((term, definition))
            seen_terms.add(term.casefold())
            seen_definitions.add(definition.casefold())
        if len(unique) < 2:
            raise QuizValidationError("Matching output contains fewer than two usable pairs.")
        unique = unique[:4]
        left = [item[0] for item in unique]
        original_right = [item[1] for item in unique]
        shuffled = list(enumerate(original_right))
        random.Random(shuffle_seed or "matching").shuffle(shuffled)
        right = [value for _, value in shuffled]
        positions = {old: new for new, (old, _) in enumerate(shuffled)}
        return {
            "type": expected, "question": question or "Match each term with its definition.",
            "left": left, "right": right, "correct_mapping": [positions[index] for index in range(len(left))],
            "explanation": explanation,
        }

    if expected == "fill_blank":
        answer = clean_text(_first(payload, "answer", "correct_answer", "blank", "value"))
        if not question or not answer:
            raise QuizValidationError("Fill Blank output is incomplete.")
        if "___" not in question and "[blank]" not in question.casefold():
            match = re.search(re.escape(answer), question, re.IGNORECASE)
            question = f"{question[:match.start()]}_____{question[match.end():]}" if match else f"{question} _____"
        return {"type": expected, "question": re.sub(r"\[blank\]", "_____", question, flags=re.IGNORECASE), "answer": answer, "explanation": explanation}

    if expected == "short_answer":
        raw_points = _first(payload, "key_points", "required_points", "marking_points", default=[])
        key_points = [clean_text(item) for item in _list(raw_points) if clean_text(item)]
        reference = _first(payload, "reference", "reference_answer", "correct_answer", "answer", "model_answer")
        if isinstance(reference, list):
            reference = "; ".join(clean_text(item) for item in reference if clean_text(item))
        reference = clean_text(reference)
        if not question or not reference:
            raise QuizValidationError("Short Answer output is incomplete.")
        return {
            "type": expected, "question": question, "reference": reference,
            "key_points": key_points, "explanation": explanation,
        }
    raise QuizValidationError(f"Unsupported quiz type: {expected}")

