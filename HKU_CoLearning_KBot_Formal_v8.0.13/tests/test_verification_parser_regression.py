import pytest
from common.quiz_parser import normalize_quiz, clean_text, QuizValidationError

@pytest.mark.parametrize("kind", ["true_false", "mcq"])
def test_numeric_zero_is_first_model_answer(kind):
    payload = {"type": kind, "question": "Does the evidence support this?", "correct_index": 0}
    if kind == "mcq":
        payload["options"] = ["A", "B", "C", "D", "E"]
    assert normalize_quiz(payload, kind)["correct_index"] == 0

@pytest.mark.parametrize("answer,expected", [("A",0),("D",3),("E",4),("0",0),(1,1),(3,3)])
def test_other_mcq_answer_representations_unchanged(answer, expected):
    payload={"type":"mcq","question":"Q?","options":["A","B","C","D","E"],"correct_index":answer}
    assert normalize_quiz(payload,"mcq")["correct_index"] == expected

def test_shared_clean_text_and_missing_index_unchanged():
    assert clean_text(0) == ""
    with pytest.raises(QuizValidationError):
        normalize_quiz({"type":"mcq","question":"Q?","options":["A","B","C","D","E"],"correct_index":None},"mcq")


def test_true_false_requires_an_explicit_answer_key():
    payload = {
        "type": "true_false",
        "question": "HTTP is not secure.",
        "explanation": "HTTP is secure.",
    }

    with pytest.raises(QuizValidationError, match="explicit answer"):
        normalize_quiz(payload, "true_false")


def test_true_false_rejects_an_unrecognized_answer_key():
    payload = {
        "type": "true_false",
        "question": "HTTP is secure.",
        "answer": "unknown",
        "explanation": "HTTP is not secure.",
    }

    with pytest.raises(QuizValidationError, match="valid answer"):
        normalize_quiz(payload, "true_false")


@pytest.mark.parametrize("value", [2, 1.99, 0.5, "1e999"])
def test_true_false_rejects_invalid_explicit_indices(value):
    payload = {
        "type": "true_false",
        "question": "HTTP transfers web content.",
        "correct_index": value,
        "explanation": "HTTP transfers web content.",
    }

    with pytest.raises(QuizValidationError, match="valid True or False index"):
        normalize_quiz(payload, "true_false")


def test_mcq_rejects_options_equal_after_case_and_terminal_punctuation():
    payload = {
        "type": "mcq",
        "question": "Which statement describes HTTP?",
        "options": [
            "HTTP transfers web content.",
            "http transfers web content",
            "SMTP transfers email.",
            "DNS resolves names.",
            "SSH provides remote access.",
        ],
        "correct_index": 0,
    }

    with pytest.raises(QuizValidationError, match="distinct options"):
        normalize_quiz(payload, "mcq")
