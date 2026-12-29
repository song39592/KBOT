import json
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from common.coze_transport import CozeTransportError
from common.quiz_engine import FocusFact, build_generation_evidence, generation_prompt
from tests.test_question_verification import sample

def test_shared_snapshot_is_exact_and_not_mutable_by_retrieval_results():
    _, package = sample()
    chunk = {"chunk_id": "long", "source_file": "x.pdf", "page": 8,
             "text": "A " * 600, "section": "S"}
    focus = FocusFact("Full focus retained beyond reference prefix.", "f", chunk)
    terms = [{"term": "Fourier transform", "definition": "A representation.", "page": 8}]
    package = build_generation_evidence(focus, [chunk], terms)
    prompt = generation_prompt("mcq", "Fourier", focus, [chunk], terms, {}, evidence_package=package)
    assert len(package["references"][0]["text"]) == 800
    assert package["references"][0]["text"] in prompt
    assert package["focus"]["text"] in prompt
    assert "Fourier transform :: A representation." in prompt
    chunk["text"] = "MUTATED"
    terms[0]["definition"] = "MUTATED"
    assert "MUTATED" not in json.dumps(package)


@pytest.mark.parametrize("failure_stage", ["request", "normalize", "grounding"])
def test_generation_fallback_diagnostics_hide_exception_payload(monkeypatch, caplog, failure_stage):
    from common import quiz_engine as engine
    quiz, _ = sample()
    chunk = {"text": "Each iteration uses one test fold and K-1 training folds."}
    focus = FocusFact(chunk["text"], "fact1", chunk)
    monkeypatch.setattr(engine, "select_focus", lambda *args: focus)
    monkeypatch.setattr(engine, "coze_quiz_types", lambda: {"mcq"})
    monkeypatch.setattr(engine, "generation_prompt", lambda *args, **kwargs: "prompt")
    monkeypatch.setattr(engine, "local_quiz", lambda *args, **kwargs: (quiz, []))
    router = Mock()
    router.config.return_value = SimpleNamespace(configured=True)
    router.request.return_value = SimpleNamespace(content="PRIVATE_RESPONSE")
    secret = "PRIVATE_TOKEN_OR_RESPONSE"
    if failure_stage == "request":
        router.request.side_effect = CozeTransportError(secret)
    def normalize(*args):
        if failure_stage == "normalize":
            raise engine.QuizValidationError(secret)
        return quiz
    calls = []
    def grounding(*args):
        calls.append(True)
        if failure_stage == "grounding" and len(calls) == 1:
            raise engine.QuizValidationError(secret)
    monkeypatch.setattr(engine, "normalize_quiz", normalize)
    monkeypatch.setattr(engine, "validate_grounding", grounding)
    with caplog.at_level("WARNING", logger="common.quiz_engine"):
        result = engine.generate_quiz("mcq", "folds", {"results": [chunk]}, [], {}, router, "private_user")
    assert result.generation_source == "local_fallback"
    assert "Quiz agent fallback" in caplog.text
    assert "stage=" + failure_stage in caplog.text
    assert secret not in caplog.text
    assert "PRIVATE_RESPONSE" not in caplog.text
    assert "private_user" not in caplog.text


def test_mcq_prompt_requests_five_options_and_a_focus_fact_answer():
    quiz, package = sample()
    chunk = package["references"][0]
    focus = FocusFact(chunk["text"], "fact1", chunk)
    prompt = generation_prompt("mcq", "folds", focus, [chunk], [], {}, evidence_package=package)
    assert "exactly five distinct options" in prompt
    assert "At least one must test the FOCUS FACT" in prompt
