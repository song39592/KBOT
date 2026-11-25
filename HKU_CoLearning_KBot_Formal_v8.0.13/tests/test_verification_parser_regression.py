import pytest
from common.quiz_parser import normalize_quiz, clean_text, QuizValidationError

@pytest.mark.parametrize("kind", ["true_false", "mcq"])
def test_numeric_zero_is_first_model_answer(kind):
    payload = {"type": kind, "question": "Does the evidence support this?", "correct_index": 0}
    if kind == "mcq":
        payload["options"] = ["A", "B", "C", "D"]
    assert normalize_quiz(payload, kind)["correct_index"] == 0

@pytest.mark.parametrize("answer,expected", [("A",0),("D",3),("0",0),(1,1),(3,3)])
def test_other_mcq_answer_representations_unchanged(answer, expected):
    payload={"type":"mcq","question":"Q?","options":["A","B","C","D"],"correct_index":answer}
    assert normalize_quiz(payload,"mcq")["correct_index"] == expected

def test_shared_clean_text_and_missing_index_unchanged():
    assert clean_text(0) == ""
    with pytest.raises(QuizValidationError):
        normalize_quiz({"type":"mcq","question":"Q?","options":["A","B","C","D"],"correct_index":None},"mcq")
