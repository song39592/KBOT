from types import SimpleNamespace

import pytest

from common.notes_engine import answer_notes, local_notes_answer, local_notes_answer_v2
from common.notes_evidence import select_passages


def refs(*texts):
    return [dict(reference_id=i, page=i, excerpt=text) for i, text in enumerate(texts, 1)]


def test_direct_evidence_beats_summary_and_exercise_below_top_three():
    items = refs("SUMMARY: Entropy and variance.", "What is entropy?",
                 "CONTENTS: entropy and variance.",
                 "Entropy measures the uncertainty in a probability distribution.")
    trace = {}
    answer = local_notes_answer("What is entropy?", items, trace=trace)
    assert answer["used_reference_ids"] == [4]
    assert trace["decisions"][3]["order"] == 1
    assert trace["decisions"][3]["gain"] == ["entropy"]


@pytest.mark.parametrize("question", [
    "Compare loss and risk.", "How is loss related to risk?",
    "How do loss function and conditional risk differ?",
])
def test_two_concepts_survive_incidental_mentions(question):
    items = refs("SUMMARY: Definition of loss function and conditional risk.",
                 "A loss function states the penalty for a wrong decision.",
                 "The expected loss is called the conditional risk.")
    assert set(local_notes_answer(question, items)["used_reference_ids"]) == {2, 3}


def test_incomplete_compound_and_mixed_question():
    items = refs("The Maxwell method estimates the spectrum by averaging observations.")
    assert not select_passages("What is the Rayleigh–Ritz method?", items)
    assert select_passages("Compare Maxwell and Rayleigh–Ritz methods.", items)


def test_ambiguous_comparison_is_not_a_page_match():
    offline = SimpleNamespace(config=lambda _: SimpleNamespace(configured=False))
    result = answer_notes("How are they different?", [{"text": "Different topics are shown here."}], offline, "test")
    assert result["evidence_status"] == "clarify"
    assert result["citations"] == []


def test_header_is_removed_and_numbered_steps_preserved():
    prefix = "University of Example Department of Communications Engineering "
    items = refs(*(prefix + text for text in ["Averaging procedure: 1. Split. 2. Transform. 3. Average.",
                                             "Welcome to the course.", "Other information."]))
    result = local_notes_answer("What is the averaging procedure?", items)
    assert "3. Average." in result["answer"] and prefix not in result["answer"]
    assert result["used_reference_ids"] == [1]


def test_duplicate_and_unmatched_text():
    text = "Entropy is a measure of uncertainty."
    items = refs(text, text)
    assert len(select_passages("Define entropy and uncertainty.", items)) == 1
    assert local_notes_answer("What is clustering?", items)["insufficient_information"]
    assert local_notes_answer_v2("What is entropy?", items)["answer"] == text



def test_missing_compound_reported_for_partial_question():
    answer = local_notes_answer("Compare Maxwell and Rayleigh–Ritz methods.",
                                refs("Maxwell uses a method of approximation."))
    assert "Rayleigh–Ritz" in answer["missing_information"]
    assert answer["used_reference_ids"] == [1]


def test_multi_term_question_cannot_exceed_three_distinct_passages():
    items = refs("Entropy means uncertainty.", "Latency means delay.",
                 "Precision means positive predictive value.", "Recall means sensitivity.")
    picks = select_passages("Compare entropy, latency, precision and recall.", items)
    assert len(picks) == 3
    assert [p.order for p in picks] == [1, 2, 3]
    assert all(p.gain for p in picks)


def test_no_standalone_exercise_as_answer():
    assert not select_passages("What is a centroid?", refs("What is a centroid?"))


def test_multiple_choice_without_solution_cannot_win_by_mention():
    items = refs("Which condition is true? (A) uniform prior (B) equal variance",
                 "A uniform prior is appropriate in the absence of background knowledge.")
    assert local_notes_answer("When can I use a uniform prior?", items)["used_reference_ids"] == [2]
    assert select_passages("Find the uniform prior quiz question.", items[:1])


def test_heading_list_is_not_an_explanation():
    items = refs("• POWER SPECTRUM: • WINDOW SELECTION: • SIGNAL MODELS:")
    assert not select_passages("What is window selection?", items)
