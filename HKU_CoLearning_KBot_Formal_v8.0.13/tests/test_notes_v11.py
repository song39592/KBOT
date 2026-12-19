"""Notes V11 tests use synthetic documents, no model download or remote services."""
from threading import RLock

import pytest

from student_app import notes_v11 as review
from student_app.notes_experiment import ExperimentError
from tests.test_notes_student_v9 import ASK, services
from tests.test_notes_v8 import URL, details, lab, payload


def row(n, page, text, doc="one", chapter="plants"):
    return dict(id=str(n), position=n, page=page, document_id=doc, chapter_id=chapter, text=text)


def test_split_question_needs_two_targets():
    assert review.split_question("How are roots formed and what feeds the leaves?") == (
        "How are roots formed", "what feeds the leaves")
    assert review.split_question("Contrast roots with leaves") == ("Contrast roots", "leaves")
    assert not review.split_question("What are the width and length of this leaf?")
    assert not review.split_question("What is a root? What is a stem? What is a leaf?")


class TwinScorer:
    def __init__(self):
        self.lock = RLock()
        self.page_scorer = self
        self.calls = []

    def passage_scores(self, q, texts):
        self.calls.append(q)
        cue = "roots" if "roots" in q else "leaves"
        return [.9 if cue in s else .2 for s in texts]

    def scores(self, q, texts):
        return [10 * s - 5 for s in self.passage_scores(q, texts)]


def test_independent_queries_find_second_page_outside_whole_question_pool():
    rows = [row(1, 5, "Young roots absorb moisture."),
            *[row(p, p, "Seasonal growth.") for p in range(11, 21)],
            row(2, 8, "Green leaves use sunlight.")]
    question = "How do roots absorb moisture and what do leaves use?"
    model = TwinScorer()
    audit = {}
    reason, evidence = review.review(model, rows, question, "plants", [5], {}, audit)
    assert [s.page for s in evidence] == [5, 8]
    assert [s.key for s in evidence] == ["1", "2"]
    assert all(s.text in rows[i]["text"] for s, i in zip(evidence, [0, -1]))
    assert len(set(model.calls)) == 2 and audit["gain"] > 1
    assert audit["branch"] == "pair" and audit["before"] == [5]
    # One page now fully supports both clauses. Adjacency alone cannot earn a second citation.
    rows[0]["text"] += " Green leaves use sunlight."
    rows[-1] = row(2, 6, "Seasonal growth.")
    assert not review.review(model, rows, question, "plants", [5], {}, {})


def test_numbered_problem_statement_and_result_are_distinct():
    rows = [row(1, 12, "Example 5.9. Given the sample, find the time constant."),
            row(2, 13, "Example 5.9. Solution: τ = 17 seconds."),
            row(3, 14, "Example 5.8. Solution: τ = 7 seconds.")]
    q = "What is the problem statement in Example 5.9 and what is the final tau?"
    evidence = review.review(TwinScorer(), rows, q, "measurement", [12], {}, {})[1]
    assert [item.page for item in evidence] == [12, 13]


def test_formula_roles_preserve_the_raw_equation():
    rows = [row(1, 5, r"[MATH] y = \frac{19}{42}"),
            row(2, 7, r"[MATH] y = \frac{42}{19}")]
    q = "Which ratio uses 19 in the denominator?"
    choice = review.review(None, rows, q, "ratio", [5], {}, {})
    assert choice[1][0].text == r"y = \frac{42}{19}" and choice[1][0].key == "2"
    assert not review.review(None, rows, q.replace("denominator", "numerator"), "ratio", [5], {}, {})
    assert not review.review(None, rows + [row(3, 8, rows[1]["text"])], q, "ratio", [5], {}, {})
    assert review._math_score("Find gamma(k)", r"\gamma(k) = 3") > review._math_score("Find gamma(k)", "γ(0) = 3")
    assert review._math_score("Use 12% and 5%", "y = 0.12 + 0.05 = 0.17") > 0
    assert review._math_score("Use 12% and 5%", "y = 0.12 + 0.50 = 0.62") == 0
    assert review._math_score("Find -19", "x = 19") == 0


def test_no_unsupported_rescue_or_mixed_source():
    rows = [row(1, 2, "Overview of reaction rates."), row(2, 3, "Solution: v = 34.25")]
    q = "What is the reaction rate at 34.25 degrees?"
    for current in ([], [9], [2, 3, 9]):
        assert not review.review(None, rows, q, "rates", current, {}, {})
    for key in ("document_id", "chapter_id"):
        mixed = [rows[0], dict(rows[1], **{key: "two"})]
        assert not review.review(None, mixed, q, "rates", [2], {}, {})


def test_attribute_guard_and_verbs():
    assert review._attribute_missing("Which exact fee was required?", ["A registration form."])
    assert not review._attribute_missing("Which exact fee was required?", ["Registration is $100."])
    assert not review._attribute_missing("What is the factor that limits growth?", ["Water."])
    assert not review._attribute_missing("Which rate is specified?", ["12% a year."])
    decision = review.review(None, [row(1, 4, "A registration form.")],
                             "Which exact fee was required?", "registration", [4], {}, {})
    assert decision[1] == []


def test_topic_alone_is_insufficient_for_semantic_switch():
    ranks = {3: dict(pair=1, guided=0, body=.5, topic=.5), 5: dict(pair=-2, guided=4, body=.55, topic=.8)}
    texts = {3: "Changes in leaf colour.", 5: "The plant stores solar energy in starch."}
    q = "Where does a plant store energy?"
    assert not review._semantic_page(q, "plant", [3], ranks, texts)
    ranks[5]["pair"] = 3
    assert review._semantic_page(q, "plant", [3], ranks, texts) == 5


def test_repeated_question_is_not_an_independent_topic():
    q = "Where does vocal activity appear in the recording?"
    ranks = {2: dict(pair=-4, guided=-4, body=.66, topic=.66),
             8: dict(pair=-10, guided=-10, body=.42, topic=.42)}
    texts = {2: "The sparrow recording contains birdsong at sunrise.",
             8: "The recording shows vocal activity in dolphins underwater."}
    assert not review._semantic_page(q, q.lower(), [2], ranks, texts)
    assert not review._semantic_page(q, "", [2], ranks, texts)
    assert review._semantic_page(q, "Dolphins", [2], ranks, texts) == 8


def test_review_comparison_does_not_use_labels(lab):
    _, client = lab
    assert b'option value="review"' in client.get("/notes").data
    data = payload("Compare Examples 1.1 and 1.2.", "review")
    data["dataset"]["cases"][0]["expected_pages"] = [2]
    response = client.post(URL + "/import", json=data)
    assert response.status_code == 200, response.json
    assert set(response.json["totals"]) == {"V10", "V11"}
    runs = {r["experiment"]["strategy"]: r for r in details(client)}
    assert sorted(runs["V11"]["routes"]["v11"]["before"]) == [1, 2]
    for r in runs.values():
        assert sorted(r["cited"]) == [1, 2] and "Hidden answer" not in r["answer"]
    assert client.get(URL + "/export.xlsx").data.startswith(b"PK")


def test_student_opt_in_and_fallback(services, monkeypatch):
    _, student, client, question = services
    assert student.config["NOTES_STRATEGY"] == "V10"
    student.config["NOTES_STRATEGY"] = "V11"
    response = client.post(ASK, json=question).json
    assert response["retrieval_strategy"] == "V11"
    assert {x["page"] for x in response["citations"]} == {1, 2}
    assert "Other chapter" not in response["answer"]

    def fail(*args):
        raise ExperimentError("Experiment unavailable")

    monkeypatch.setattr(review, "review", fail)
    fallback = client.post(ASK, json=question).json
    assert fallback["retrieval_strategy"] == "V10"
    assert fallback["citations"] == response["citations"]
