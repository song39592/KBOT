import json
from types import SimpleNamespace

import pytest

from common.quiz_engine import (
    FocusFact, QuizUnavailableError, _fact_mcq, _mcq_option_quality, _relation_mcq,
    _usable_true_false_fact, validate_grounding,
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


def test_mcq_separates_fragmented_operators_from_intact_formulas():
    assert _mcq_option_quality("The running time is O(n log n).")
    assert _mcq_option_quality("The transform uses log(x) and ω.")
    assert not _mcq_option_quality("The running time is O(n l o g n).")
    assert not _mcq_option_quality("The transform uses l o g (x) and ω.")


def test_relation_mcq_skips_a_damaged_distractor_and_keeps_five_clean_options():
    chunk = {"text": (
        "• Light sensor: Measures the intensity of incident light.\n"
        "• Signal analyzer: Computes a spectrum in O(M l o g M) time.\n"
        "• Thermometer: Measures the temperature of a fluid.\n"
        "• Barometer: Measures the ambient air pressure.\n"
        "• Hygrometer: Measures the humidity of the air.\n"
        "• Accelerometer: Measures the acceleration of a device."
    )}
    focus = FocusFact("Measures the intensity of incident light.", "light", chunk)
    quiz = _relation_mcq(focus, [chunk], "")
    assert quiz is not None
    assert len(quiz["options"]) == 5
    assert all("l o g" not in opt for opt in quiz["options"])
    assert quiz["options"][quiz["correct_index"]] == focus.text.rstrip(".")
    validate_grounding(quiz, [chunk], [], focus)


def test_relation_mcq_rejects_a_nearby_fact_with_only_weak_word_overlap():
    fact = "Optical sensors detect light and report changes to controllers."
    chunk = {"text": (
        f"{fact}\n"
        "• Pressure monitor: Sensors detect pressure in sealed pipes.\n"
        "• Thermometer: Measures the temperature of a fluid.\n"
        "• Barometer: Measures the ambient air pressure.\n"
        "• Hygrometer: Measures the humidity of the air."
    )}
    assert _relation_mcq(FocusFact(fact, "optical", chunk), [chunk], "") is None
