"""V4 uses the student's knowledge point only when the chapter supplies evidence."""
import pytest
from flask import Flask, session

from common.knowledge_client import KnowledgeServiceError
from common.notes_topic import retrieve_notes
from student_app.blueprints.notes import run_retrieval


def chunk(page, text, chapter="course"):
    return dict(chunk_id=str(page), page=page, text=text, chapter_id=chapter)


class Search:
    def __init__(self, primary, extra=None):
        self.calls = []
        self.responses = [primary, extra]

    def search(self, query, chapter, limit, used):
        self.calls.append((query, chapter, limit))
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        assert result is not None
        return dict(results=result[:limit], pool=[dict(chunk_id=c["chunk_id"]) for c in result])


def ask(client, question, topic):
    app = Flask(__name__)
    app.secret_key = "unit-test"
    app.extensions["knowledge_client"] = client
    trace = {}
    with app.test_request_context():
        session["student_username"] = "student"
        # An unresolved or locally resolved pronoun must not invoke a remote router.
        answer = run_retrieval(question, "course", topic, None, trace)
    return answer, trace


@pytest.mark.parametrize("topic", ["", "classifier", "Signal representation", "variance",
                                  "What is variance?", "one alpha beta gamma delta epsilon zeta theta"])
def test_uninformative_topic_preserves_candidates(topic):
    items = [chunk(5, "Variance is a measure of dispersion.")]
    client = Search(items)
    data, effective = retrieve_notes(client, "What is variance?", "course", topic)
    assert effective == "What is variance?" and data["results"] == items
    assert data["topic_audit"]["source"] == "question"
    assert len(client.calls) == 1


@pytest.mark.parametrize("question, topic", [
    ("How does Bartlett reduce variance?", "Welch"),
    ("How does uneven-sampling affect variance?", "equal-sampling variance"),
])
def test_explicit_query_constraints(question, topic):
    data, _ = retrieve_notes(Search([]), question, "course", topic)
    assert data["topic_audit"]["reason"].startswith("Preserved explicit")


QUESTION = "How does averaging reduce variance?"
TOPIC = "variance reduction"
MATCH = "Variance reduction by averaging can reduce the fluctuations in spectral estimates."


def test_last_chunk_can_rank_first_without_mutating_original():
    from common.notes_engine import references_from_chunks
    from common.notes_evidence import select_passages

    items = [chunk(i, f"Section {i} deals with spectral estimates.") for i in range(1, 8)]
    items.append(chunk(8, MATCH))
    data, question = retrieve_notes(Search(items), QUESTION, "course", TOPIC)
    first = data["results"][0]
    assert first["question_rank"] == 8 and "topic_terms" not in items[-1]
    assert len(data["results"]) == 8 and not data["topic_audit"]["extra_search"]
    refs = references_from_chunks(data["results"])
    picks = select_passages(question, refs, topic_by_ref={1: first["topic_terms"]})
    assert picks[0].ref == 1 and picks[0].topic_bonus == pytest.approx(0.12)
    assert select_passages(question, refs, topic_by_ref={1: ["unrelated"]})[0].topic_bonus == 0


def test_extra_chunk_is_bounded_deduplicated_and_chapter_scoped():
    items = [chunk(i, "Averaging can reduce variance.") for i in range(1, 9)]
    client = Search(items, [chunk(1, "Same chunk"), chunk(9, "Other " + MATCH, "other"),
                            chunk(10, MATCH), chunk(11, "Another " + MATCH)])
    data, _ = retrieve_notes(client, QUESTION, "course", TOPIC)
    assert client.calls == [(QUESTION, "course", 8), (TOPIC, "course", 8)]
    assert [c["page"] for c in data["results"]] == [10, 1, 2, 3, 4, 5, 6, 7]
    assert data["pool"][-1]["chunk_id"] == "10" and data["candidate_count"] == 9
    assert data["topic_audit"]["added"] == 10


def test_overly_frequent_hint_and_unrelated_bullets_do_not_promote():
    items = [chunk(i, f"Study {i} " + MATCH) for i in range(6)]
    data, _ = retrieve_notes(Search(items), QUESTION, "course", TOPIC)
    assert data["results"] == items and data["topic_audit"]["source"] == "question"
    client = Search([], [chunk(5, "Entropy • Averaging can reduce variance.")])
    data, _ = retrieve_notes(client, QUESTION, "course", "entropy")
    assert data["results"] == []


def test_only_optional_service_errors_are_suppressed():
    error = KnowledgeServiceError("offline")
    items = [chunk(1, "Averaging reduces variance.")]
    data, _ = retrieve_notes(Search(items, error), QUESTION, "course", TOPIC)
    assert data["results"] == items and data["topic_audit"]["reason"] == "Optional search unavailable"
    with pytest.raises(KnowledgeServiceError):
        retrieve_notes(Search(error), QUESTION, "course", TOPIC)


def test_single_explicit_reference_resolved_locally():
    answer, trace = ask(Search([], [chunk(21, "Entropy is a measure of uncertainty.")]),
                        "What is it?", "entropy")
    assert [c["page"] for c in answer["citations"]] == [21]
    assert trace["search"]["topic_audit"]["effective"] == "What is entropy?"


def test_pair_can_preserve_two_definitions_beyond_eight():
    items = [chunk(17, "The expected loss is called the conditional risk.")]
    items.extend(chunk(i, "Unrelated material on frequency.") for i in range(1, 8))
    items.append(chunk(12, "A loss function states the penalty for a wrong decision."))
    client = Search([], items)
    answer, trace = ask(client, "How are they different?", "loss, risk")
    assert client.calls[-1] == ("loss, risk", "course", 16)
    assert len(trace["search"]["results"]) == 8
    assert {c["page"] for c in answer["citations"]} == {17, 12}


@pytest.mark.parametrize("topic, extra", [
    ("classifier", None), ("loss, risk", [chunk(1, "Loss is a penalty.")]),
    ("entropy, entropy", None), ("loss, risk", KnowledgeServiceError("offline")),
    ("loss, risk", [chunk(11, "Risk is expected loss.", "other")]),
])
def test_unresolved_comparison_clarifies_without_citation(topic, extra):
    answer, trace = ask(Search([chunk(1, "Overview of the course.")], extra),
                        "How are they different?", topic)
    assert answer["evidence_status"] == "clarify" and not answer["citations"]
    assert trace["search"]["topic_audit"]["source"] == "clarify"
