import json
from types import SimpleNamespace

import pytest

from common.quiz_engine import (
    FocusFact, QuizUnavailableError, _fact_mcq, _usable_true_false_fact, validate_grounding,
)
from common.quiz_parser import QuizValidationError, quiz_has_slide_artifact
from knowledge_service.document_parser import _table_row_blocks, _text_blocks
from student_app.blueprints.exercise import _has_saved_quiz


@pytest.mark.parametrize("fact", [
    "Column 4: Can be implemented as filter banks.",
    "Wu, HKU 2.2 Application of FFT Time-domain y[n] = Σ h[k] x[n-k] "
    "Frequency domain Y(z) = X(z)H(z) ■ Discrete-time convolution is equivalent to multiplication.",
])
def test_extracted_slide_fragments_are_ineligible(fact):
    assert not _usable_true_false_fact(fact)


def test_mcq_requires_a_named_subject_even_after_bullet_cleanup():
    fact = FocusFact("Hence, one can compute FIR filtering by FFT.", "fft", {})
    with pytest.raises(QuizUnavailableError):
        _fact_mcq(fact, [], "Application of FFT")


@pytest.mark.parametrize("field", ["question", "options", "left", "right", "explanation"])
def test_square_in_generated_or_saved_quiz(field):
    quiz = {"type": "mcq", "question": "Which statement describes FIR filtering?"}
    value = "■ Hence, one can compute FIR filtering by FFT."
    quiz[field] = [value] if field in {"options", "left", "right"} else value
    with pytest.raises(QuizValidationError, match="slide fragment"):
        validate_grounding(quiz, [], [])
    record = SimpleNamespace(current_quiz_json=json.dumps({
        "quiz_id": "old", "quiz_type": "mcq", "quiz": quiz,
    }))
    assert not _has_saved_quiz(record, "mcq")


def test_parser_preserves_bullet_boundary_and_math():
    blocks = _text_blocks("Time-domain y[n] = Σ h[k] x[n-k]\n■ Convolution corresponds to multiplication.")
    assert len(blocks) == 2
    assert blocks[1].kind == "bullet"
    assert "■" not in blocks[1].text
    assert not quiz_has_slide_artifact({"question": "What do 𝐱, Σ and ω represent?"})


def test_table_without_header_uses_the_actual_row_subject():
    blocks = _table_row_blocks([["Method", None], ["Spectral estimators", "Can be implemented as filter banks"]])
    assert "Spectral estimators: Can be implemented" in blocks[0].text
    assert not _table_row_blocks([["Method", None], [None, "Can be implemented as filter banks"]])
