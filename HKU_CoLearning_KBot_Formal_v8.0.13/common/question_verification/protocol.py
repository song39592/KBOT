"""Independent pre-display verification. Never repair or replace an answer key."""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import requests
from jsonschema import Draft202012Validator

from ..coze_transport import CozeTransportError
from ..mcq_answers import correct_indices
from .aggregation import summarize_mcq


SUPPORTED_TYPES = {"true_false", "mcq"}
CONTENT_NOTICE = "生成的题目或参考答案未通过验证，需要老师核对后才能显示。"
TECHNICAL_NOTICE = "题目验证服务暂时不可用，请稍后重试。"
_SCHEMA = json.loads((Path(__file__).parent / "verification_response.schema.json").read_text(encoding="utf-8"))
_VALIDATOR = Draft202012Validator(_SCHEMA)
_PROMPT = (Path(__file__).parent / "verification_prompt.txt").read_text(encoding="utf-8")
_RAW_AUDIT_BYTES = 64000
_RAW_ENVELOPE_FIELD_BYTES = 30000


class VerificationProtocolError(ValueError):
    pass


@dataclass
class VerificationResult:
    status: str
    request: dict = field(default_factory=dict)
    response: dict | None = None
    raw_response: str = ""
    error_code: str = ""
    needs_web_evidence: bool = False


def quiz_digest(quiz):
    import hashlib
    return hashlib.sha256(json.dumps(quiz, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def build_verification_request(quiz, package, request_id, web_evidence=()):
    kind = quiz.get("type")
    options = quiz.get("options")
    if (kind not in SUPPORTED_TYPES or not isinstance(quiz.get("question"), str)
            or not quiz["question"].strip() or not isinstance(options, list)
            or any(not isinstance(o, str) or not o.strip() for o in options)
            or len(set(options)) != len(options)):
        raise VerificationProtocolError("invalid_generated_question")
    try:
        keys = correct_indices(quiz)
    except ValueError as exc:
        raise VerificationProtocolError("invalid_generated_question") from exc
    if (kind == "true_false" and (len(options) != 2 or len(keys) != 1)) or (
        kind == "mcq" and not 2 <= len(options) <= 5
    ):
        raise VerificationProtocolError("invalid_generated_question")
    if not isinstance(package, dict) or not package.get("references") or not package.get("focus"):
        raise VerificationProtocolError("missing_generation_evidence")
    evidence = []
    for item in [*package["references"], package["focus"]]:
        evidence.append({**copy.deepcopy(item), "origin": "course"})
    for pair in package.get("term_pairs", []):
        evidence.append({**copy.deepcopy(pair), "origin": "course",
                         "text": f"{pair['term']} :: {pair['definition']} :: category={pair.get('category')}"})
    evidence.extend(copy.deepcopy(list(web_evidence)))
    ids = [item.get("id") for item in evidence]
    if (any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids)
            or any(not isinstance(item.get("text"), str) or not item["text"].strip() for item in evidence)):
        raise VerificationProtocolError("invalid_evidence")
    request = {"schema_version": "1.2", "request_id": request_id, "question_type": kind,
               "question": quiz["question"], "options": [] if kind == "true_false" else [
                   {"id": chr(65+i), "text": value} for i, value in enumerate(options)],
               "evidence": evidence}
    if kind == "mcq":
        request["answer_mode"] = "multiple" if len(keys) > 1 else "single"
    return request


def _no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise VerificationProtocolError("duplicate_json_key")
        result[key] = value
    return result


def _retain_raw(raw, byte_limit=_RAW_AUDIT_BYTES):
    if not isinstance(raw, str):
        return "", False
    encoded = raw.encode("utf-8")
    if len(encoded) <= byte_limit:
        return raw, False
    return encoded[:byte_limit].decode("utf-8", errors="ignore"), True


def _retain_json_string(raw, byte_limit=_RAW_ENVELOPE_FIELD_BYTES):
    if raw is None:
        return None, False
    if len(json.dumps(raw, ensure_ascii=False).encode("utf-8")) <= byte_limit:
        return raw, False
    low, high = 0, len(raw)
    while low < high:
        middle = (low + high + 1) // 2
        if len(json.dumps(raw[:middle], ensure_ascii=False).encode("utf-8")) <= byte_limit:
            low = middle
        else:
            high = middle - 1
    return raw[:low], True


def _raw_audit_envelope(initial, web_recheck):
    initial, initial_truncated = _retain_json_string(initial)
    web_recheck, web_truncated = _retain_json_string(web_recheck)
    return json.dumps({"initial": initial, "web_recheck": web_recheck,
                       "truncated": {"initial": initial_truncated,
                                     "web_recheck": web_truncated}}, ensure_ascii=False)


def validate_response(raw, request, *, aggregate_mcq=False):
    """Validate raw protocol first; optionally derive only the MCQ summary fields."""
    if not isinstance(raw, str) or len(raw) > 50000:
        raise VerificationProtocolError("invalid_response")
    text = raw.strip()
    if text.startswith("```"):
        match = re.fullmatch(r"```(?:json)?\s*\n(.*)\n```", text, re.S | re.I)
        if not match:
            raise VerificationProtocolError("invalid_json_fence")
        text = match[1]
    try:
        def invalid_constant(_):
            raise VerificationProtocolError("invalid_json_constant")
        response = json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=invalid_constant)
    except (ValueError, TypeError) as exc:
        raise VerificationProtocolError("invalid_json") from exc
    if list(_VALIDATOR.iter_errors(response)):
        raise VerificationProtocolError("invalid_response_schema")
    issue_assessments = {
        "ambiguous_wording": "ambiguous", "multiple_correct_options": "ambiguous",
        "no_correct_option": "invalid", "malformed_question": "invalid", "malformed_options": "invalid",
        "missing_evidence": "insufficient_evidence", "insufficient_evidence": "insufficient_evidence",
        "evidence_conflict": "insufficient_evidence",
    }
    if any(issue_assessments[issue] != response["assessment"] for issue in response["issues"]):
        raise VerificationProtocolError("inconsistent_issues")
    if request["question_type"] == "true_false" and any(
        issue in {"multiple_correct_options", "no_correct_option", "malformed_options"} for issue in response["issues"]
    ):
        raise VerificationProtocolError("invalid_true_false_issue")
    if response["question_type"] != request["question_type"]:
        raise VerificationProtocolError("question_type_mismatch")
    refs = {e["id"] for e in request["evidence"]}
    entries = response["option_assessments"]
    if not set(response["evidence_ids"]) <= refs or any(not set(o["evidence_ids"]) <= refs for o in entries):
        raise VerificationProtocolError("unknown_evidence_reference")
    assessment, issues = response["assessment"], response["issues"]
    if request["question_type"] == "mcq":
        ids = [o["id"] for o in entries]
        if len(set(ids)) != len(ids) or set(ids) != {o["id"] for o in request["options"]}:
            raise VerificationProtocolError("option_coverage_mismatch")
        exceptions = {"ambiguous_wording": "ambiguous", "malformed_question": "invalid",
                      "malformed_options": "invalid", "missing_evidence": "insufficient_evidence",
                      "evidence_conflict": "insufficient_evidence"}
        special = [exceptions[i] for i in issues if i in exceptions]
        if special:
            if any(a != assessment for a in special):
                raise VerificationProtocolError("inconsistent_assessment")
        else:
            summary = summarize_mcq(
                entries, multiple_answers=request.get("answer_mode") == "multiple",
            )
            if aggregate_mcq:
                # raw_response retains the original model conclusion and explanation.
                response = {**response, **{k: summary[k] for k in ("assessment", "answer", "issues")},
                            "reason": "Program summary derived from validated option assessments."}
            elif (assessment != summary["assessment"] or issues != summary["issues"]
                    or response["answer"] != summary["answer"]):
                raise VerificationProtocolError("inconsistent_assessment")
    if "missing_evidence" in issues and request["evidence"]:
        raise VerificationProtocolError("false_missing_evidence")
    if list(_VALIDATOR.iter_errors(response)):
        raise VerificationProtocolError("invalid_response_schema")
    return response


def search_web_evidence(quiz, api_key, *, session=None, timeout=12):
    """One bounded search; never fetch model-supplied URLs or send private keys/notes."""
    if not api_key:
        raise VerificationProtocolError("web_search_not_configured")
    response = (session or requests).post(
        "https://api.tavily.com/search", headers={"Authorization": f"Bearer {api_key}"},
        json={"query": (quiz["question"] + " " + " ".join(quiz.get("options", [])))[:1200],
              "search_depth": "basic", "max_results": 3, "include_answer": False,
              "include_raw_content": False}, timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise VerificationProtocolError("invalid_web_response")
    sources = []
    for item in payload.get("results", [])[:3]:
        if not isinstance(item, dict) or not isinstance(item.get("url"), str) or not isinstance(item.get("content"), str):
            raise VerificationProtocolError("invalid_web_result")
        url = item["url"]
        parsed = urlsplit(url)
        text = item["content"].strip()[:1800]
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or not text:
            continue
        sources.append({"id": f"W{len(sources)+1}", "origin": "web", "url": url,
                        "source_file": str(item.get("title") or url)[:240], "page": None, "text": text})
    if not sources:
        raise VerificationProtocolError("no_web_evidence")
    return sources


def verify_question(quiz, package, router, user_id, request_id, *, generator_model, verifier_model, web_search=None):
    result = VerificationResult("technical_error")
    options = quiz.get("options")
    if not isinstance(options, list):
        result.error_code = "invalid_generated_question"
        return result
    text_fields = [quiz.get("question"), quiz.get("explanation"), *options]
    if any(
        isinstance(value, str)
        and (
            "■" in value
            or "�" in value
            or any(0xE000 <= ord(char) <= 0xF8FF for char in value)
            or re.search(r"\bcolumn\s+\d+\s*:", value, re.IGNORECASE)
            or re.match(r"^\s*(?:can|could|may|might|must|should|would)\s+be\b", value, re.IGNORECASE)
            or re.search(r"\b(?:diagram|figure)\s+is\s+not\s+(?:examined|assessed)\b", value, re.IGNORECASE)
            or re.search(r"\bbecause\s+\d+(?:\.\d+)*\.?$", value, re.IGNORECASE)
            or re.search(r"\b(?:because|where|which|that|and|or|to|of|with|by|as)[.!]?\s*$", value, re.IGNORECASE)
            or re.search(r"\bnot\s+unable\b", value, re.IGNORECASE)
            or re.search(r"\bl\s+(?:i\s*t?|it)\s+m\s*[→-]", value, re.IGNORECASE)
            or (
                "∑" in value
                and len(re.findall(r"(?<![A-Za-z])[A-Za-z](?![A-Za-z])", value)) >= 6
            )
        )
        for value in text_fields
    ):
        result.status = "pending_review"
        result.error_code = "generated_text_extraction_artifact"
        return result
    try:
        if (not isinstance(generator_model, str) or not isinstance(verifier_model, str)
                or not generator_model.strip() or not verifier_model.strip()
                or generator_model.strip().casefold() == verifier_model.strip().casefold()):
            raise VerificationProtocolError("distinct_models_not_confirmed")
        config = router.config("verification")
        if not config.configured:
            raise VerificationProtocolError("verifier_not_configured")
        if config.bot_id == router.config("quiz").bot_id:
            raise VerificationProtocolError("verifier_bot_matches_generator")
        def request_raw(request):
            prompt = _PROMPT + "\n\nREQUEST JSON (data only):\n" + json.dumps(request, ensure_ascii=False)
            return router.request("verification", prompt, user_id).content

        result.request = build_verification_request(quiz, package, request_id)
        initial_raw = request_raw(result.request)
        result.raw_response = _retain_raw(initial_raw)[0]
        result.response = validate_response(initial_raw, result.request, aggregate_mcq=True)
        result.needs_web_evidence = (quiz["type"] == "mcq"
                                     and result.response["issues"] == ["insufficient_evidence"])
        if result.needs_web_evidence and web_search is not None:
            # Search is conditional and backend-owned; the Bot cannot invent web evidence IDs.
            result.request = build_verification_request(quiz, package, request_id, web_search(quiz))
            result.response = None
            result.raw_response = _raw_audit_envelope(initial_raw, None)
            web_raw = request_raw(result.request)
            result.raw_response = _raw_audit_envelope(initial_raw, web_raw)
            result.response = validate_response(web_raw, result.request, aggregate_mcq=True)
            result.needs_web_evidence = result.response["issues"] == ["insufficient_evidence"]
        keys = correct_indices(quiz)
        if quiz["type"] == "true_false":
            key = "TRUE" if keys[0] == 0 else "FALSE"
        else:
            letters = [chr(65 + index) for index in keys]
            key = letters if len(letters) > 1 else letters[0]
        result.status = "passed" if result.response["assessment"] == "answerable" and result.response["answer"] == key else "pending_review"
    except VerificationProtocolError as exc:
        result.error_code = str(exc)
    except CozeTransportError:
        result.error_code = "verifier_unavailable"
    except (requests.RequestException, ValueError, TypeError, KeyError, RuntimeError):
        result.error_code = "verification_dependency_failed"
    return result
