from pathlib import Path

import pytest

from common.quiz_engine import (
    FocusFact, QuizUnavailableError, _fact_mcq, _mcq_option_quality,
    _prepare_short_answer_quiz, _short_answer_question_matches_evidence,
    _usable_true_false_fact, validate_grounding,
)
from common.quiz_parser import QuizValidationError, has_slide_artifact
from knowledge_service.document_parser import fact_sentences


@pytest.mark.parametrize("heading", ["Chapter 7", "Chapter Seven", "Lecture VII"])
def test_chapter_is_not_a_learning_objective(heading):
    fact = "An accelerometer measures acceleration along a sensitive axis."
    chunk = {"section": heading, "facts": [{"text": fact}], "text": fact}
    focus = FocusFact(fact, "sensor", chunk)
    generic = f"Can you explain {heading}?"
    assert not _short_answer_question_matches_evidence(generic, focus, [fact])
    quiz, _ = _prepare_short_answer_quiz({"question": generic}, focus, [chunk], heading)
    assert quiz["question"] == "What does an accelerometer measure?"
    validate_grounding(quiz, [chunk], [], focus)
    with pytest.raises(QuizValidationError):
        validate_grounding(dict(quiz, question=generic), [chunk], [], focus)


def test_cached_footnote_cannot_become_numeric_distractor():
    fact = "Modern accelerometers are often small micro electro-mechanical systems 1."
    assert not fact_sentences(fact)
    assert not _usable_true_false_fact(fact)
    assert not _mcq_option_quality(fact.replace("1.", "2."))
    with pytest.raises(QuizUnavailableError):
        _fact_mcq(FocusFact(fact, "sensor", {}), [], "")


@pytest.mark.parametrize("text", ["The constellation was declared complete on 23 June 2020.",
                                  "Output is large when Ω = 0.", "The gain equals 2."])
def test_numeric_content_is_retained(text):
    assert not has_slide_artifact(text)


def test_bundled_slide_six():
    import pdfplumber

    pdf = Path(__file__).resolve().parents[1] / "test_data/Ch-3_Enabling_Technologies_2025.pdf"
    with pdfplumber.open(pdf) as document:
        text = document.pages[5].extract_text()
    assert "electro-mechanical systems 1" in text
    facts = fact_sentences(text)
    assert not any("systems 1" in fact for fact in facts)
    assert any("two capacitors" in fact for fact in facts)
