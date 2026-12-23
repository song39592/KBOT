"""Offline regressions for generated questions, including the two teacher reports."""
from __future__ import annotations

import json

import pytest

from common.grading_engine import local_semantic_grade, normalize_grading
from common.quiz_engine import (
    FocusFact, QuizUnavailableError, _prepare_short_answer_quiz, generate_quiz,
    generation_prompt, local_quiz, validate_grounding,
)
from common.quiz_parser import QuizValidationError
from tests.test_short_answer_quality import StaticRouter


def source(fact, section="Introduction", key="f1", page=1):
    return {
        "text": fact, "section": section, "page": page, "source_file": "notes.pdf",
        "chunk_id": key, "facts": [{"text": fact, "fact_key": key}],
    }


def generate(*chunks, topic="", kind="short_answer", terms=None, response=None):
    return generate_quiz(kind, topic, {"results": list(chunks)}, terms or [], {},
                         StaticRouter(quiz_content=json.dumps(response) if response else ""),
                         "test", allow_agent=response is not None)


def grade(quiz, answer):
    return local_semantic_grade(answer, quiz["reference"], 1, quiz["key_points"])["score"]


COMBINATION = (
    "2.6 The Auto.ARIMA algorithm The Hyndman-Khandakar algorithm combines unit root tests, "
    "minimisation of the AICc and Maximum Likelihood Estimation to obtain an ARIMA model."
)
PARALLEL = (
    "The simplest way is to employ different models for different variables "
    "Model for variable 1 AR Input Output Model for variable 2 AR Input Output"
)


def test_named_method_list_has_three_independent_answer_spans():
    chunk = source(COMBINATION, "2. INTRODUCTION TO ARIMA")
    result = generate(chunk, topic="estimation")
    quiz = result.quiz
    assert quiz["question"] == (
        "Which three techniques does the Hyndman-Khandakar algorithm combine to obtain an ARIMA model?"
    )
    assert quiz["key_points"] == ["unit root tests", "minimisation of the AICc", "Maximum Likelihood Estimation"]
    assert grade(quiz, "Unit root tests.") == 33
    assert grade(quiz, ", ".join(quiz["key_points"])) == 100
    assert len(result.citations) == 1
    assert result.citations[0]["reference_id"] == 1
    assert all(point in result.citations[0]["excerpt"] for point in quiz["key_points"])
    validate_grounding(quiz, [chunk], [], result.focus)
    with pytest.raises(QuizValidationError):
        validate_grounding(dict(quiz, question="How do the three applications of ARIMA work?"), [chunk], [], result.focus)


def test_caption_is_not_an_answer_and_does_not_define_the_concept():
    chunk = source(PARALLEL, "1. INTRODUCTION TO VECTOR AUTOREGRESSION")
    quiz = generate(chunk, topic="vector autoregression").quiz
    assert "two time series" in quiz["question"] and "AR models" in quiz["question"]
    assert quiz["key_points"] == ["employ different models for different variables"]
    assert "Input" not in quiz["reference"]
    for correct in ("Use a separate model for each variable.", "Use one AR model per series.",
                    "Use a single AR model per variable, not a joint model.",
                    "Fit a separate AR model to each series, using its own past values."):
        assert grade(quiz, correct) == 100
    for incorrect in ("Do not employ different models for different variables.",
                      "Use the same model for different variables.", "Fit a joint model for all variables."):
        assert grade(quiz, incorrect) == 0
    # Do not infer AR, a specific count or a forecasting task from a title alone.
    plain = generate(source(PARALLEL.split(" Model for")[0], "Methods")).quiz
    assert "AR" not in plain["question"]
    assert "two" not in plain["question"]


def test_fragmented_goal_and_heading_never_replace_the_actual_algorithm():
    chunk = source(COMBINATION.replace("model.", "mode"), "2. INTRODUCTION TO ARIMA")
    quiz = generate(chunk, topic="estimation").quiz
    assert quiz["question"] == "Which three techniques does the Hyndman-Khandakar algorithm combine?"
    assert "ARIMA mode" not in quiz["explanation"]
    assert len(quiz["key_points"]) == 3


def test_mcq_skips_a_caption_and_keeps_the_replacement_reference():
    bad = source("Receiver • This information is used to calculate a position.", "GPS")
    good = source("A GPS receiver requires 4 satellites for positioning.", "GPS", "f2", 2)
    item = generate(bad, good, kind="mcq")
    assert "GPS receiver" in item.quiz["question"]
    assert item.focus.fact_key == "f2"
    assert item.citations[0]["page"] == 2


def test_negation_does_not_receive_a_keyword_upgrade():
    point = "Employ different models for different variables."
    raw = {"score": 100, "reasoning": "The answer includes all the expected words.",
           "key_point_results": [{"index": 1, "credit": 100, "comment": "The phrase was found."}]}
    graded = normalize_grading(raw, point, 1, [point], "Do not employ different models for different variables.")
    assert graded["score"] == 0
    assert not graded["is_correct"]


@pytest.mark.parametrize("fact, expected", [
    ("A sensor measures the ambient temperature.", "What does a sensor measure?"),
    ("The receivers detect the radio signals.", "What do the receivers detect?"),
    ("An encoder converts text into a sequence of integers.", "What input does an encoder convert, and what is the output?"),
    ("A clock works by counting periodic oscillations.", "How does a clock work?"),
    ("The error is proportional to the step size.", "How does the error vary with the step size?"),
    ("The gain depends on the feedback resistance.", "What does the gain depend on?"),
    ("The receiver uses radio signals to estimate its position.", "What does the receiver use to estimate its position?"),
    ("The signal is attenuated because the cable absorbs energy.", "Why is the signal attenuated?"),
    ("❑ If the price falls, ❑ the buyer must pay the loss to the exchange.", "If the price falls, what must the buyer do?"),
    ("❑ If the future price drop, ❑ The buyer has to pay the loss to the exchange.", "If the futures price drops, what must the buyer do?"),
    ("When the temperature increases, the resistance falls.", "What happens to the resistance when the temperature increases?"),
    ("A stationary series has ➢ constant mean ➢ constant variance ➢ stable autocovariance",
     "What three properties characterise a stationary series?"),
])
def test_questions_follow_the_predicate(fact, expected):
    item = generate(source(fact, "Chapter 2"))
    assert item.quiz["question"] == expected


def test_unrelated_facts_do_not_turn_into_a_numbered_rubric():
    first = source("A sensor measures the ambient temperature.", "Sensors")
    other = source("A barometer measures atmospheric pressure.", "Sensors", "f2", 2)
    item = generate(first, other)
    assert item.quiz["key_points"] == ["the ambient temperature"]
    assert grade(item.quiz, "Ambient temperature.") == 100
    assert item.quiz["explanation"] == first["text"]
    assert [ref["page"] for ref in item.citations] == [1]


@pytest.mark.parametrize("bad", [
    "The simplest way is to use it.",
    "It has an initial margin.",
    "The selected point is a general introduction to this unit.",
    "Step 1: The sequence is processed by the receiver.",
    "Summary: The method is good for engineering applications.",
])
def test_no_generic_stem_or_topic_substitution(bad):
    chunk = source(bad, "2. INTRODUCTION")
    with pytest.raises(QuizUnavailableError):
        generate(chunk)


def test_reselects_only_in_scope_facts_and_keeps_focus_citations_aligned():
    unusable = source("It has an initial margin.", "Sensors")
    unrelated = source("A battery stores electrical energy.", "Batteries", "b", 2)
    sensor = source("A sensor measures temperature in the chamber.", "Sensors", "c", 3)
    quiz = generate(unusable, unrelated, sensor, topic="Sensors")
    assert quiz.focus.fact_key == "c"
    assert quiz.citations[0]["page"] == 3
    assert quiz.evidence_package["focus"]["chunk_id"] == "c"
    assert quiz.quiz["question"] == "What does a sensor measure?"
    with pytest.raises(QuizUnavailableError):
        generate(unusable, unrelated, topic="Sensors")


@pytest.mark.parametrize("wrong", [
    "According to the course notes, explain the selected point about 2. Sensors?",
    "How would you describe a sensor using the course notes?",
    "What are the advantages of a sensor?",
    "Why does a sensor measure temperature?",
    "What does a sensor measure, and what is the cost of a sensor?",
])
def test_bad_agent_stem_is_repaired_without_using_its_answer(monkeypatch, wrong):
    monkeypatch.setenv("COZE_QUIZ_TYPES", "all")
    chunk = source("A sensor measures temperature in the chamber.", "Sensors")
    response = {"type": "short_answer", "question": wrong, "key_points": ["Bad answer."],
                "reference": "Bad answer.", "explanation": "Bad answer."}
    item = generate(chunk, topic="Sensors", response=response)
    assert item.quiz["question"] == "What does a sensor measure?"
    assert item.quiz["key_points"] == ["temperature in the chamber"]


def test_named_agent_variant_is_preserved_and_uses_server_evidence():
    chunk = source("An accelerometer measures acceleration along a sensitive axis.", "Sensors")
    focus = FocusFact(chunk["text"], "f1", chunk)
    candidate = "What physical quantity does an accelerometer measure?"
    quiz, _ = _prepare_short_answer_quiz({"question": candidate}, focus, [chunk], "Sensors")
    assert quiz["question"] == candidate
    validate_grounding(quiz, [chunk], [], focus)
    prompt = generation_prompt("short_answer", "Sensors", focus, [chunk], [], {})
    assert "self-contained question" in prompt and "Do not mention course notes" in prompt


def test_match_instructions_keep_mapping_and_skip_placeholder_terms():
    text = ("• Trend: a sustained change in the overall direction of a time series.\n"
            "• Seasonality: a repeating pattern at a fixed frequency.\n"
            "• Step 1: the first task in the list of instructions.")
    chunk = source(text, "Time series")
    focus = FocusFact("A time series has a trend.", "f", chunk)
    quiz, _ = local_quiz("matching", focus, [chunk], [], "Time series")
    assert quiz["question"] == "Match each term with its definition."
    assert set(quiz["left"]) == {"Trend", "Seasonality"}
    for term, index in zip(quiz["left"], quiz["correct_mapping"]):
        assert f"{term}: {quiz['right'][index]}" in text
    validate_grounding(quiz, [chunk], [], focus)


def test_glossary_instruction_and_agent_matching_repair(monkeypatch):
    monkeypatch.setenv("COZE_QUIZ_TYPES", "all")
    pairs = [("Antenna", "Receives signals from a satellite."),
             ("Decoder", "Converts signals into digital data."),
             ("Display", "Shows the position to the user.")]
    terms = [dict(category="Receiver components", term=term, definition=definition) for term, definition in pairs]
    chunk = source("A receiver has three main components.", "Receiver components")
    raw = {"type": "matching", "question": "Match each course-note term with its supported definition.",
           "pairs": pairs}
    for response in (None, raw):
        item = generate(chunk, topic="Receiver components", kind="matching", terms=terms, response=response)
        quiz = item.quiz
        assert quiz["question"] == "Match each component with its function."
        assert [(term, quiz["right"][i]) for term, i in zip(quiz["left"], quiz["correct_mapping"])] == pairs
