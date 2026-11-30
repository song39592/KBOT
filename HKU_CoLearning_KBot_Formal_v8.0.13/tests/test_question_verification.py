import copy
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from common.coze_transport import AgentKind, CozeTransportError
from common.quiz_engine import FocusFact
from common.question_verification.evidence import build_generation_evidence
from common.question_verification.protocol import (
    VerificationProtocolError, build_verification_request, validate_response,
    verify_question, search_web_evidence,
)


def sample():
    chunk = {"chunk_id": "c1", "source_file": "course.pdf", "page": 4,
             "section": "CV", "text": "Each iteration uses one test fold and K-1 training folds."}
    focus = FocusFact(chunk["text"], "fact1", chunk)
    package = build_generation_evidence(focus, [chunk], [])
    quiz = {"type": "mcq", "question": "How many training folds when K=4?",
            "options": ["3", "1", "2", "4"], "correct_index": 0,
            "explanation": "PRIVATE EXPLANATION"}
    return quiz, package


def answer(request, key="A"):
    return {"schema_version": "1.2", "question_type": request["question_type"],
            "option_assessments": [
                {"id": o["id"], "verdict": "supported" if o["id"] == key else "contradicted",
                 "reason": "The stated fold count establishes this result.", "evidence_ids": ["R1"]}
                for o in request["options"]],
            "assessment": "answerable", "answer": key, "issues": [],
            "reason": "The evidence establishes the answer.", "evidence_ids": ["R1"]}


def uncertain_answer(request, key="A"):
    result = answer(request, key)
    result["option_assessments"][1]["verdict"] = "undetermined"
    result["option_assessments"][1]["reason"] = "The supplied evidence does not settle this option."
    return result


def router_for(response):
    router = Mock()
    router.config.side_effect = lambda kind: SimpleNamespace(
        configured=True, bot_id="generator" if kind == AgentKind.QUIZ else "verifier")
    router.request.return_value = SimpleNamespace(content=json.dumps(response))
    return router


def multiple_sample():
    quiz, package = sample()
    quiz.update(
        question="Which fold counts are valid examples?",
        options=["3", "1", "4", "2", "5"],
        correct_indices=[0, 2],
    )
    quiz.pop("correct_index")
    return quiz, package


def multiple_answer(request, supported=("A", "C")):
    return {
        "schema_version": "1.2",
        "question_type": "mcq",
        "option_assessments": [
            {
                "id": option["id"],
                "verdict": "supported" if option["id"] in supported else "contradicted",
                "reason": "The supplied evidence establishes this option's status.",
                "evidence_ids": ["R1"],
            }
            for option in request["options"]
        ],
        # The deterministic runtime must derive the set from the option verdicts,
        # even if an older published verifier still reports the old single-answer summary.
        "assessment": "ambiguous",
        "answer": None,
        "issues": ["multiple_correct_options"],
        "reason": "More than one option is supported.",
        "evidence_ids": ["R1"],
    }




def test_request_keeps_evidence_and_option_order_without_answer_leakage():
    quiz, package = sample()
    req = build_verification_request(quiz, package, "request1")
    assert [o["text"] for o in req["options"]] == quiz["options"]
    assert "correct_index" not in json.dumps(req)
    assert "PRIVATE EXPLANATION" not in json.dumps(req)
    assert req["evidence"][0]["text"] == package["references"][0]["text"]
    assert req["evidence"][0]["page"] == 4


def test_multiple_answer_request_exposes_mode_without_leaking_private_key_or_count():
    quiz, package = multiple_sample()
    req = build_verification_request(quiz, package, "multiple-request")
    encoded = json.dumps(req)
    assert req["answer_mode"] == "multiple"
    assert [option["text"] for option in req["options"]] == quiz["options"]
    assert "correct_indices" not in encoded
    assert "PRIVATE EXPLANATION" not in encoded
    assert "required_answer_count" not in encoded


def test_multiple_answer_exact_supported_set_passes_and_mismatch_blocks():
    quiz, package = multiple_sample()
    request = build_verification_request(quiz, package, "multiple-pass")
    passed = verify_question(
        quiz, package, router_for(multiple_answer(request)), "student", "multiple-pass",
        generator_model="gemini", verifier_model="gpt",
    )
    assert passed.status == "passed"
    assert passed.response["answer"] == ["A", "C"]

    mismatch = verify_question(
        quiz, package, router_for(multiple_answer(request, supported=("A", "B"))),
        "student", "multiple-mismatch", generator_model="gemini", verifier_model="gpt",
    )
    assert mismatch.status == "pending_review"
    assert mismatch.response["answer"] == ["A", "B"]


@pytest.mark.parametrize("correct_indices,supported", [
    ([0, 2], ("A", "C")),
    ([0, 2, 4], ("A", "C", "E")),
])
def test_multiple_answer_verification_accepts_different_exact_key_counts(
    correct_indices, supported
):
    quiz, package = multiple_sample()
    quiz["correct_indices"] = correct_indices
    request = build_verification_request(quiz, package, f"count-{len(correct_indices)}")

    result = verify_question(
        quiz,
        package,
        router_for(multiple_answer(request, supported=supported)),
        "student",
        f"count-{len(correct_indices)}",
        generator_model="gemini",
        verifier_model="gpt",
    )

    assert result.status == "passed"
    assert result.response["answer"] == list(supported)


def test_three_answer_key_blocks_when_verifier_supports_only_two():
    quiz, package = multiple_sample()
    quiz["correct_indices"] = [0, 2, 4]
    request = build_verification_request(quiz, package, "three-key-mismatch")

    result = verify_question(
        quiz,
        package,
        router_for(multiple_answer(request, supported=("A", "C"))),
        "student",
        "three-key-mismatch",
        generator_model="gemini",
        verifier_model="gpt",
    )

    assert result.status == "pending_review"
    assert result.response["answer"] == ["A", "C"]


def test_extraction_artifact_is_blocked_before_verifier_call():
    quiz, package = sample()
    quiz.update(
        question="Which statement correctly describes ■ Hence, one?",
        options=[
            "■ Hence, one can not compute FIR filtering by FFT.",
            "■ Hence, one can compute FIR filtering by FFT.",
        ],
        correct_index=1,
    )
    router = router_for(answer(build_verification_request(quiz, package, "artifact"), "B"))

    result = verify_question(
        quiz, package, router, "student", "artifact",
        generator_model="gemini", verifier_model="gpt",
    )

    assert result.status == "pending_review"
    assert result.error_code == "generated_text_extraction_artifact"
    router.request.assert_not_called()


def test_complete_question_ending_in_used_as_reaches_verifier():
    quiz, package = sample()
    quiz.update(
        question=(
            "In the context of using EMG to assess muscle fatigue, what can the rate "
            "of change in the spectrum's centroid value (MNF) be used as?"
        ),
        options=[
            "an index of fatigue",
            "a measure of maximum muscle strength",
            "an indicator of nerve conduction velocity",
            "a direct measurement of lactic acid levels",
        ],
        correct_indices=[0],
        explanation="The rate of change can be taken as an index of fatigue.",
    )
    quiz.pop("correct_index")
    request = build_verification_request(quiz, package, "complete-used-as-question")
    router = router_for(answer(request, "A"))

    result = verify_question(
        quiz, package, router, "student", "complete-used-as-question",
        generator_model="gemini", verifier_model="gpt",
    )

    assert result.status == "passed"
    assert result.error_code == ""
    router.request.assert_called_once()


def test_table_column_label_is_blocked_before_verifier_call():
    quiz, package = sample()
    quiz.update(question="Column 4: Can be implemented as filter banks.")
    router = router_for(answer(build_verification_request(quiz, package, "column-label")))

    result = verify_question(
        quiz, package, router, "student", "column-label",
        generator_model="gemini", verifier_model="gpt",
    )

    assert result.status == "pending_review"
    assert result.error_code == "generated_text_extraction_artifact"
    router.request.assert_not_called()


def test_embedded_table_column_label_is_blocked_before_verifier_call():
    quiz, package = sample()
    quiz.update(question="DWT. Column 3: Can be implemented as filter banks.")
    router = router_for(answer(build_verification_request(quiz, package, "embedded-column")))

    result = verify_question(
        quiz, package, router, "student", "embedded-column",
        generator_model="gemini", verifier_model="gpt",
    )

    assert result.status == "pending_review"
    assert result.error_code == "generated_text_extraction_artifact"
    router.request.assert_not_called()


def test_explanation_artifact_is_blocked_before_verifier_call():
    quiz, package = sample()
    quiz["explanation"] = "The answer follows from ■ a damaged extracted bullet."
    router = router_for(answer(build_verification_request(quiz, package, "bad-explanation")))

    result = verify_question(
        quiz, package, router, "student", "bad-explanation",
        generator_model="gemini", verifier_model="gpt",
    )

    assert result.status == "pending_review"
    assert result.error_code == "generated_text_extraction_artifact"
    router.request.assert_not_called()


def test_non_list_options_fail_closed_without_raising():
    quiz, package = sample()
    quiz["options"] = 7
    router = router_for({})

    result = verify_question(
        quiz, package, router, "student", "bad-options",
        generator_model="gemini", verifier_model="gpt",
    )

    assert result.status == "technical_error"
    assert result.error_code == "invalid_generated_question"
    router.request.assert_not_called()


def test_subjectless_modal_statement_is_blocked_before_verifier_call():
    quiz, package = sample()
    quiz.update(question="Can be implemented easily as filter banks.")
    router = router_for(answer(build_verification_request(quiz, package, "modal-fragment")))

    result = verify_question(
        quiz, package, router, "student", "modal-fragment",
        generator_model="gemini", verifier_model="gpt",
    )

    assert result.status == "pending_review"
    assert result.error_code == "generated_text_extraction_artifact"
    router.request.assert_not_called()


@pytest.mark.parametrize("question", [
    "The CWT value \uf0e6 \uf0f7 is continuous-time filtering.",
    "The diagram is not examined.",
])
def test_unreadable_formula_glyphs_and_exam_notes_are_blocked_before_verifier_call(question):
    quiz, package = sample()
    quiz.update(question=question)
    router = router_for(answer(build_verification_request(quiz, package, "bad-source-text")))

    result = verify_question(
        quiz, package, router, "student", "bad-source-text",
        generator_model="gemini", verifier_model="gpt",
    )

    assert result.status == "pending_review"
    assert result.error_code == "generated_text_extraction_artifact"
    router.request.assert_not_called()


def test_numbered_reason_lead_is_blocked_before_verifier_call():
    quiz, package = sample()
    quiz.update(
        question=(
            "For biomedical signals that often have components that range from spikes "
            "to slow waves, CWTs can be put to good use because 2."
        )
    )
    router = router_for(answer(build_verification_request(quiz, package, "numbered-reason")))

    result = verify_question(
        quiz, package, router, "student", "numbered-reason",
        generator_model="gemini", verifier_model="gpt",
    )

    assert result.status == "pending_review"
    assert result.error_code == "generated_text_extraction_artifact"
    router.request.assert_not_called()


@pytest.mark.parametrize("question", [
    "For biomedical signals, CWTs can be put to good use because.",
    "The periodogram is given as P ( f ) = T N S N∑n − 1 = 0 w [ n ] x [ n ] e − j ( 2 n ffS ) , π (3.3).",
    "Spectral estimation is not unable to identify time-variant components.",
])
def test_incomplete_formula_or_double_negative_text_is_blocked_before_verifier_call(question):
    quiz, package = sample()
    quiz.update(question=question)
    router = router_for(answer(build_verification_request(quiz, package, "quality-artifact")))

    result = verify_question(
        quiz, package, router, "student", "quality-artifact",
        generator_model="gemini", verifier_model="gpt",
    )

    assert result.status == "pending_review"
    assert result.error_code == "generated_text_extraction_artifact"
    router.request.assert_not_called()


def test_multiple_answer_uncertainty_requests_web_and_stays_blocked_without_it():
    quiz, package = multiple_sample()
    request = build_verification_request(quiz, package, "multiple-uncertain")
    response = multiple_answer(request)
    response["option_assessments"][1]["verdict"] = "undetermined"
    response["option_assessments"][1]["evidence_ids"] = []
    result = verify_question(
        quiz, package, router_for(response), "student", "multiple-uncertain",
        generator_model="gemini", verifier_model="gpt",
    )
    assert result.status == "pending_review"
    assert result.needs_web_evidence is True
    assert result.response["assessment"] == "insufficient_evidence"


@pytest.mark.parametrize("resolve_uncertainty,expected_status", [
    (True, "passed"),
    (False, "pending_review"),
])
def test_multiple_answer_web_recheck_requires_a_complete_exact_set(
    resolve_uncertainty, expected_status,
):
    quiz, package = multiple_sample()
    initial_request = build_verification_request(quiz, package, "multiple-web")
    initial = multiple_answer(initial_request)
    initial["option_assessments"][1].update(verdict="undetermined", evidence_ids=[])
    web = [{
        "id": "W1", "origin": "web", "url": "https://example.edu/folds",
        "source_file": "Folds", "page": None, "text": "The option claims are resolved.",
    }]
    web_request = build_verification_request(quiz, package, "multiple-web", web)
    final = multiple_answer(web_request)
    if not resolve_uncertainty:
        final["option_assessments"][1].update(verdict="undetermined", evidence_ids=[])
        final.update(
            assessment="insufficient_evidence", answer=None,
            issues=["insufficient_evidence"],
        )
    router = router_for({})
    router.request.side_effect = [
        SimpleNamespace(content=json.dumps(initial)),
        SimpleNamespace(content=json.dumps(final)),
    ]
    search = Mock(return_value=web)
    result = verify_question(
        quiz, package, router, "student", "multiple-web",
        generator_model="gemini", verifier_model="gpt", web_search=search,
    )
    assert result.status == expected_status
    assert result.needs_web_evidence is (not resolve_uncertainty)
    search.assert_called_once_with(quiz)
    assert router.request.call_count == 2


def test_true_false_request_and_response_require_empty_assessments():
    quiz, package = sample()
    quiz.update(type="true_false", options=["True", "False"], correct_index=0)
    req = build_verification_request(quiz, package, "tf")
    assert req["options"] == []
    res = answer(req, "TRUE")
    validate_response(json.dumps(res), req)
    res["option_assessments"] = [{"id": "TRUE", "verdict": "supported", "reason": "R1", "evidence_ids": ["R1"]}]
    with pytest.raises(VerificationProtocolError):
        validate_response(json.dumps(res), req)


@pytest.mark.parametrize("mutation", ["duplicate", "missing", "unknown_ref", "wrong_type", "bad_summary", "no_citation"])
def test_response_rejects_inconsistent_or_untraceable_outputs(mutation):
    quiz, package = sample()
    req = build_verification_request(quiz, package, "r")
    res = answer(req)
    if mutation == "duplicate": res["option_assessments"][1] = res["option_assessments"][0]
    if mutation == "missing": res["option_assessments"].pop()
    if mutation == "unknown_ref": res["option_assessments"][0]["evidence_ids"] = ["W999"]
    if mutation == "wrong_type": res["question_type"] = "true_false"
    if mutation == "bad_summary": res["option_assessments"][1]["verdict"] = "supported"
    if mutation == "no_citation": res["option_assessments"][0]["evidence_ids"] = []
    with pytest.raises(VerificationProtocolError): validate_response(json.dumps(res), req)


@pytest.mark.parametrize("raw", ['{"schema_version":"1.2","schema_version":"1.2"}', 'prefix {"x":1}', '{"x": NaN}', '```json\n{"x":1}'])
def test_parser_never_repairs_untrusted_json(raw):
    quiz, package = sample()
    with pytest.raises(VerificationProtocolError): validate_response(raw, build_verification_request(quiz, package, "r"))


def test_fenced_complete_response_can_be_parsed():
    quiz, package = sample()
    req = build_verification_request(quiz, package, "r")
    assert validate_response("```json\n" + json.dumps(answer(req)) + "\n```", req)["answer"] == "A"


def test_agreement_passes_and_disagreement_is_pending():
    quiz, package = sample()
    req = build_verification_request(quiz, package, "r")
    router = router_for(answer(req))
    result = verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt")
    assert result.status == "passed"
    assert router.request.call_args.args[0] == "verification"
    assert "PRIVATE EXPLANATION" not in router.request.call_args.args[1]
    quiz["correct_index"] = 1
    assert verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt").status == "pending_review"


def test_timeout_and_same_model_fail_closed_without_content_verdict():
    quiz, package = sample()
    router = router_for({})
    router.request.side_effect = CozeTransportError("secret upstream error")
    res = verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt")
    assert res.status == "technical_error" and "secret" not in res.error_code
    router.reset_mock()
    res = verify_question(quiz, package, router, "student", "r", generator_model="gpt", verifier_model="gpt")
    assert res.status == "technical_error"
    router.request.assert_not_called()


def test_web_search_sends_no_answer_or_course_text_and_preserves_real_sources():
    quiz, package = sample()
    session = Mock()
    session.post.return_value.json.return_value = {"results": [{"url": "https://example.edu/cv", "title": "CV", "content": "One test fold; K-1 training folds."}]}
    sources = search_web_evidence(quiz, "private-key", session=session)
    assert sources[0]["id"] == "W1" and sources[0]["url"] == "https://example.edu/cv"
    sent = session.post.call_args.kwargs["json"]
    assert "PRIVATE EXPLANATION" not in json.dumps(sent)
    assert package["references"][0]["text"] not in json.dumps(sent)
    assert sent["max_results"] == 3 and sent["search_depth"] == "basic"
    assert session.post.call_args.args[0] == "https://api.tavily.com/search"


def test_web_failure_does_not_silently_claim_offline_verification_pass():
    quiz, package = sample()
    request = build_verification_request(quiz, package, "r")
    router = router_for(uncertain_answer(request))
    def failed(_): raise RuntimeError("search unavailable")
    res = verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt", web_search=failed)
    assert res.status == "technical_error"
    assert res.error_code == "verification_dependency_failed"
    assert router.request.call_count == 1
    assert res.needs_web_evidence is True
    assert res.response["assessment"] == "insufficient_evidence"
    assert json.loads(res.raw_response)["option_assessments"][1]["verdict"] == "undetermined"


@pytest.mark.parametrize("change", ["duplicate_id", "foreign_citation", "inconsistent_summary", "tf_nonempty", "nonfinite", "duplicate_json_key"])
def test_response_cannot_bypass_context_checks(change):
    quiz, package = sample()
    req = build_verification_request(quiz, package, "r")
    data = answer(req)
    if change == "duplicate_id": data["option_assessments"][1]["id"] = "A"
    if change == "foreign_citation": data["option_assessments"][1]["evidence_ids"] = ["W-fake"]
    if change == "inconsistent_summary": data["option_assessments"][1]["verdict"] = "supported"
    if change == "tf_nonempty":
        req["question_type"] = "true_false"
        data["question_type"] = "true_false"
        data["answer"] = "TRUE"
    raw = json.dumps(data)
    if change == "nonfinite": raw = raw.replace('"reason": "The evidence establishes the answer."', '"reason": NaN')
    if change == "duplicate_json_key": raw = raw[:-1] + ', "answer": "A"}'
    with pytest.raises(VerificationProtocolError): validate_response(raw, req)


def test_retrieved_web_evidence_reaches_model_and_is_retained_for_audit():
    quiz, package = sample()
    req = build_verification_request(quiz, package, "r")
    web = [{"id": "W1", "origin": "web", "url": "https://example.edu/course", "text": "Three folds train when K=4.", "source_file": "Course", "page": None}]
    web_req = build_verification_request(quiz, package, "r", web)
    response = answer(web_req)
    response["option_assessments"][0]["evidence_ids"] = ["W1"]
    response["evidence_ids"] = ["W1"]
    router = router_for(response)
    initial = uncertain_answer(req)
    router.request.side_effect = [SimpleNamespace(content=json.dumps(initial)),
                                  SimpleNamespace(content=json.dumps(response))]
    result = verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt", web_search=lambda _: web)
    assert result.status == "passed"
    assert result.request["evidence"][-1] == web[0]
    assert "https://example.edu/course" in router.request.call_args_list[1].args[1]
    assert "https://example.edu/course" not in router.request.call_args_list[0].args[1]
    assert router.request.call_count == 2
    assert json.loads(result.raw_response)["initial"] == json.dumps(initial)
    assert json.loads(result.raw_response)["web_recheck"] == json.dumps(response)


def test_web_search_is_not_used_when_first_verdict_is_already_decisive():
    quiz, package = sample()
    req = build_verification_request(quiz, package, "r")
    router = router_for(answer(req))
    search = Mock()
    result = verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt", web_search=search)
    assert result.status == "passed"
    search.assert_not_called()
    assert router.request.call_count == 1


def test_web_recheck_remains_blocked_when_uncertainty_is_not_resolved():
    quiz, package = sample()
    req = build_verification_request(quiz, package, "r")
    web = [{"id": "W1", "origin": "web", "url": "https://example.edu/course", "text": "Relevant but incomplete evidence.", "source_file": "Course", "page": None}]
    web_req = build_verification_request(quiz, package, "r", web)
    router = router_for({})
    router.request.side_effect = [SimpleNamespace(content=json.dumps(uncertain_answer(req))),
                                  SimpleNamespace(content=json.dumps(uncertain_answer(web_req)))]
    result = verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt", web_search=lambda _: web)
    assert result.status == "pending_review"
    assert result.needs_web_evidence is True
    assert router.request.call_count == 2


def test_invalid_initial_response_is_retained_for_audit():
    quiz, package = sample()
    router = router_for({})
    router.request.return_value = SimpleNamespace(content="not-json")
    result = verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt")
    assert result.status == "technical_error"
    assert result.error_code == "invalid_json"
    assert result.raw_response == "not-json"


def test_invalid_web_recheck_is_retained_without_response_mismatch():
    quiz, package = sample()
    initial_req = build_verification_request(quiz, package, "r")
    web = [{"id": "W1", "origin": "web", "url": "https://example.edu/course", "text": "Incomplete evidence.", "source_file": "Course", "page": None}]
    router = router_for({})
    initial_raw = json.dumps(uncertain_answer(initial_req))
    router.request.side_effect = [SimpleNamespace(content=initial_raw), SimpleNamespace(content="not-json")]
    result = verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt", web_search=lambda _: web)
    audit = json.loads(result.raw_response)
    assert result.status == "technical_error"
    assert result.error_code == "invalid_json"
    assert result.response is None
    assert audit["initial"] == initial_raw
    assert audit["web_recheck"] == "not-json"


def test_failed_web_recheck_transport_marks_missing_second_raw_without_mismatch():
    quiz, package = sample()
    initial_req = build_verification_request(quiz, package, "r")
    web = [{"id": "W1", "origin": "web", "url": "https://example.edu/course", "text": "Incomplete evidence.", "source_file": "Course", "page": None}]
    router = router_for({})
    initial_raw = json.dumps(uncertain_answer(initial_req))
    router.request.side_effect = [SimpleNamespace(content=initial_raw), CozeTransportError("upstream unavailable")]
    result = verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt", web_search=lambda _: web)
    audit = json.loads(result.raw_response)
    assert result.status == "technical_error"
    assert result.error_code == "verifier_unavailable"
    assert result.response is None
    assert audit["initial"] == initial_raw
    assert audit["web_recheck"] is None


def test_two_round_raw_audit_fits_mysql_text_byte_limit_and_marks_truncation():
    quiz, package = sample()
    initial_req = build_verification_request(quiz, package, "r")
    web = [{"id": "W1", "origin": "web", "url": "https://example.edu/course", "text": "Three folds train when K=4.", "source_file": "Course", "page": None}]
    web_req = build_verification_request(quiz, package, "r", web)
    initial_raw = json.dumps(uncertain_answer(initial_req)) + (" " * 33000)
    final_raw = json.dumps(answer(web_req)) + (" " * 33000)
    router = router_for({})
    router.request.side_effect = [SimpleNamespace(content=initial_raw), SimpleNamespace(content=final_raw)]
    result = verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt", web_search=lambda _: web)
    audit = json.loads(result.raw_response)
    assert result.status == "passed"
    assert len(result.raw_response.encode("utf-8")) <= 64000
    assert audit["truncated"]["initial"] is True
    assert audit["truncated"]["web_recheck"] is True


def test_all_web_results_empty_or_insecure_fail_closed():
    session = Mock()
    session.post.return_value.json.return_value = {"results": [{"url": "http://example.edu", "content": "text"}]}
    with pytest.raises(VerificationProtocolError): search_web_evidence(sample()[0], "key", session=session)


def test_true_false_cannot_report_multiple_correct_options():
    quiz, package = sample()
    quiz.update(type="true_false", options=["True", "False"], correct_index=0)
    req = build_verification_request(quiz, package, "r")
    raw = json.dumps({"schema_version": "1.2", "question_type": "true_false", "option_assessments": [],
                      "assessment": "ambiguous", "answer": None, "issues": ["multiple_correct_options"],
                      "reason": "Invalid TF combination.", "evidence_ids": ["R1"]})
    with pytest.raises(VerificationProtocolError): validate_response(raw, req)


def test_actual_retrieved_web_evidence_is_available_and_persistable_for_model():
    quiz, package = sample()
    web = [{"id": "W1", "origin": "web", "url": "https://example.edu/cv", "source_file": "CV", "page": None, "text": "Three folds train in four-fold CV."}]
    initial_req = build_verification_request(quiz, package, "r")
    web_req = build_verification_request(quiz, package, "r", web)
    result_data = answer(web_req)
    result_data["option_assessments"][0]["evidence_ids"] = ["W1"]
    result_data["evidence_ids"] = ["W1"]
    router = router_for(result_data)
    router.request.side_effect = [SimpleNamespace(content=json.dumps(uncertain_answer(initial_req))),
                                  SimpleNamespace(content=json.dumps(result_data))]
    search = Mock(return_value=web)
    result = verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt", web_search=search)
    assert result.status == "passed"
    assert result.request["evidence"][-1]["url"] == "https://example.edu/cv"
    assert "W1" in router.request.call_args_list[1].args[1]
    search.assert_called_once_with(quiz)
    assert router.request.call_count == 2


def test_ambiguity_and_conflicting_sources_are_held_for_review():
    quiz, package = sample()
    req = build_verification_request(quiz, package, "r")
    response = answer(req)
    response["option_assessments"][1]["verdict"] = "supported"
    response.update(assessment="ambiguous", answer=None, issues=["multiple_correct_options"])
    router = router_for(response)
    assert verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt").status == "pending_review"
    response.update(assessment="insufficient_evidence", issues=["evidence_conflict"])
    router = router_for(response)
    assert verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt").status == "pending_review"






def test_mixed_unknown_mcq_requires_insufficient_evidence_without_repair():
    quiz, package = sample()
    req = build_verification_request(quiz, package, "mixed-verdict")
    response = answer(req)
    response["option_assessments"][1]["verdict"] = "undetermined"
    response["option_assessments"][1]["reason"] = "The evidence does not settle this claim."
    with pytest.raises(VerificationProtocolError, match="inconsistent_assessment"):
        validate_response(json.dumps(response), req)
    response.update(assessment="insufficient_evidence", answer=None, issues=["insufficient_evidence"])
    assert validate_response(json.dumps(response), req)["answer"] is None
    from common.question_verification.protocol import _PROMPT
    assert 'A=supported, B=undetermined, C=contradicted, D=contradicted' in _PROMPT


def test_separate_verifier_uses_shared_token_without_changing_team_router():
    from common.question_verification.transport import VerificationRouter
    generator = Mock()
    generator.config.return_value = SimpleNamespace(configured=True, bot_id="generator")
    config = {"COZE_ENABLED": True, "COZE_API_BASE": "https://api.test", "COZE_TOKEN": "shared-test",
              "COZE_VERIFICATION_TOKEN": "", "COZE_VERIFICATION_BOT_ID": "verifier"}
    router = VerificationRouter(generator, config)
    assert router.config("verification").token == "shared-test"
    assert router.config("verification").stream is False
    assert router.config("quiz").bot_id == "generator"
    assert list(router.client.configs) == [AgentKind.QUIZ]
    assert not hasattr(AgentKind, "VERIFICATION")


def test_separate_verifier_does_not_enable_ai_when_disabled():
    from common.question_verification.transport import VerificationRouter
    router = VerificationRouter(Mock(), {"COZE_ENABLED": False, "COZE_API_BASE": "https://api.test",
                                        "COZE_TOKEN": "secret", "COZE_VERIFICATION_BOT_ID": "verifier"})
    assert not router.config("verification").configured


@pytest.mark.parametrize("verdicts,assessment,expected_answer,needs_web", [
    (["supported", "undetermined", "contradicted", "contradicted"], "insufficient_evidence", None, True),
    (["supported", "supported", "contradicted", "contradicted"], "ambiguous", None, False),
    (["contradicted"] * 4, "invalid", None, False),
])
def test_runtime_aggregates_mcq_without_changing_raw_option_judgments(verdicts, assessment, expected_answer, needs_web):
    quiz, package = sample()
    req = build_verification_request(quiz, package, "r")
    original = answer(req)
    for entry, verdict in zip(original["option_assessments"], verdicts):
        entry["verdict"] = verdict
    router = router_for(original)
    raw = router.request.return_value.content
    result = verify_question(quiz, package, router, "student", "r", generator_model="gemini", verifier_model="gpt")
    assert result.status == "pending_review"
    assert result.error_code == ""
    assert result.response["assessment"] == assessment
    assert result.response["answer"] == expected_answer
    assert result.response["option_assessments"] == original["option_assessments"]
    assert result.raw_response == raw
    assert result.needs_web_evidence is needs_web
    assert quiz["correct_index"] == 0
    assert router.request.call_count == 1


@pytest.mark.parametrize("issue,assessment", [
    ("malformed_question", "invalid"), ("malformed_options", "invalid"),
    ("ambiguous_wording", "ambiguous"), ("evidence_conflict", "insufficient_evidence"),
])
def test_runtime_aggregation_keeps_special_conditions(issue, assessment):
    quiz, package = sample()
    req = build_verification_request(quiz, package, "r")
    original = answer(req)
    original.update(assessment=assessment, answer=None, issues=[issue])
    result = verify_question(quiz, package, router_for(original), "student", "r", generator_model="gemini", verifier_model="gpt")
    assert result.status == "pending_review"
    assert result.response == original
    assert result.needs_web_evidence is False


@pytest.mark.parametrize("mutation,code", [
    ("unknown_ref", "unknown_evidence_reference"), ("duplicate", "option_coverage_mismatch"),
    ("schema", "invalid_response_schema"), ("missing_evidence", "false_missing_evidence"),
])
def test_runtime_aggregation_preserves_protocol_rejections(mutation, code):
    quiz, package = sample()
    req = build_verification_request(quiz, package, "r")
    original = answer(req)
    original["option_assessments"][1]["verdict"] = "undetermined"
    if mutation == "unknown_ref":
        original["option_assessments"][0]["evidence_ids"] = ["W999"]
    elif mutation == "duplicate":
        original["option_assessments"][1] = copy.deepcopy(original["option_assessments"][0])
    elif mutation == "schema":
        original["option_assessments"][1]["verdict"] = "false"
    else:
        original.update(assessment="insufficient_evidence", answer=None, issues=["missing_evidence"])
    result = verify_question(quiz, package, router_for(original), "student", "r", generator_model="gemini", verifier_model="gpt")
    assert result.status == "technical_error"
    assert result.error_code == code



def test_runtime_summary_cannot_pass_without_required_summary_citations():
    quiz, package = sample()
    req = build_verification_request(quiz, package, "r")
    original = answer(req)
    original.update(assessment="insufficient_evidence", answer=None,
                    issues=["insufficient_evidence"], evidence_ids=[])
    result = verify_question(quiz, package, router_for(original), "student", "r", generator_model="gemini", verifier_model="gpt")
    assert result.status == "technical_error"
    assert result.error_code == "invalid_response_schema"


def test_runtime_summary_uses_option_verdicts_before_comparing_private_key():
    quiz, package = sample()
    req = build_verification_request(quiz, package, "r")
    original = answer(req, "B")
    original["answer"] = "A"
    result = verify_question(quiz, package, router_for(original), "student", "r", generator_model="gemini", verifier_model="gpt")
    assert result.status == "pending_review"
    assert result.response["answer"] == "B"
    assert json.loads(result.raw_response)["answer"] == "A"
    assert quiz["correct_index"] == 0
