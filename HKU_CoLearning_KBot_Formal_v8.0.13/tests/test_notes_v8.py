from io import BytesIO

import pytest
from openpyxl import load_workbook

from knowledge_service.repository import KnowledgeRepository
from student_app.app import create_app
from student_app.notes_experiment import ExperimentError, ROUTE_TRIAL
from student_app.notes_lab import install
from student_app.notes_pairs import Segment, example_numbers, example_index
from student_app.notes_routes import _answer, _definition, independent_parts


class Encoder:
    def similarities(self, rows, question):
        return [0.8] * len(rows), 0, 1

    def passage_scores(self, query, texts):
        return [0.8] * len(texts)


@pytest.mark.parametrize("question", [
    "What's the difference between loss and risk in Bayes classifier?",
    "How does loss compare with risk in Bayes classifier?",
])
def test_shared_qualifier(question):
    assert independent_parts(question) == ("loss in Bayes classifier", "risk in Bayes classifier")


def test_no_ambiguous_anchor():
    assert example_numbers("Compare Examples 4.1 and 4.1") is None
    assert example_numbers("Compare Examples 4.1, 4.2 and 4.3") is None
    assert example_numbers("Compare Examples 4.1, 4.2, and 4.3") is None
    assert not example_index([Segment(1, "Example 2.1"), Segment(1, "Example 2.2"),
                              Segment(1, "Answer: A seasonal pattern recurs over time.")])
    assert independent_parts("Which signals have spikes and noise?") is None


def test_same_page_context_and_alignment():
    intro = "Exclude the initial spike in the chart."
    answer = "The first spike is lag zero. The final order is three."
    chunks = [dict(page=12, chunk_id="a", text=intro), dict(page=12, chunk_id="b", text=answer)]
    trace = dict(search=dict(results=chunks, topic_audit={"effective": "Which spike and which order?"}),
                 method="control", decisions=[], sentences=[dict(text=intro, ref=1)])
    original = dict(answering_source="local_fallback")
    assert _answer(trace, [Segment(12, "Unrelated claim", key="b")], original) is None
    result = _answer(trace, [Segment(12, answer, key="b")] * 2, original)
    assert result["answer"].count(answer) == 1 and intro in result["answer"]
    assert {r["chunk_id"] for r in result["citations"]} == {"a", "b"}
    assert result["evidence_status"] == "partial"


def test_same_page_anchor_requires_body_match(lab):
    _, client = lab
    question = "In Example 1.1 what is entropy and how is uncertainty measured?"
    assert client.post(URL + "/import", json=payload(question)).status_code == 200
    row, = details(client)
    assert row["routes"]["reason"] == "Shared example answer"
    assert row["cited"] == [1]
    missing = payload("In Example 1.1 what is entropy and how is velocity calculated?")
    assert client.post(URL + "/import", json={**missing, "label": "missing"}).status_code == 200
    assert not details(client)[0]["routes"]["applied"]


@pytest.fixture
def lab(tmp_path):
    store = KnowledgeRepository(tmp_path / "notes")
    store.upload(b"Example 1.1. Estimate the uncertainty in a probability distribution.", "chapter.txt")
    chapter = store.chapters()[0]
    with store._connect() as db:
        for i, (page, text) in enumerate([
                (1, "ANS: Entropy measures uncertainty in a distribution."),
                (2, "Example 1.2. Variance"),
                (2, "Answer: Variance measures dispersion around the mean.")], 1):
            db.execute("""INSERT INTO chunks SELECT ?, document_id, chapter_id, chapter_label,
                section_id, section_label, ?, ?, ?, ? FROM chunks WHERE chapter_id=? LIMIT 1""",
                       (f"id{i}", page, i, text, f"key{i}", chapter["id"]))
    store.upload(b"Example 1.1. Answer: Wrong chapter with similar terms.", "other.txt")
    app = create_app(dict(TESTING=True, SECRET_KEY="test", COZE_ENABLED=False,
                          SQLALCHEMY_DATABASE_URI="sqlite:///:memory:"))
    install(app, store, "unused")
    app.extensions.update(knowledge_client=store, lab_encoder=Encoder())
    client = app.test_client()
    with client.session_transaction() as s:
        s["student_username"] = "test"
    return app, client


def payload(q, strategy="V8-D"):
    case = dict(id="id", category="Test", topic="general", question=q,
                expected_answer="Hidden answer", expected_pages=[1])
    return dict(label="trial", strategy=strategy, depth=22, weight=0.4,
                dataset=dict(source_file="chapter.txt", cases=[case]))


URL = "/api/notes/lab"


def details(client):
    return [client.get(URL + "/" + r["id"]).json["row"] for r in client.get(URL).json["rows"]]


def test_batch_replay_and_export(lab):
    _, client = lab
    assert b'option value="routes"' in client.get("/notes").data
    body = payload("Compare Examples 1.1 and 1.2.", "routes")
    batch = client.post(URL + "/import", json=body).json
    assert batch["count"] == len(ROUTE_TRIAL) == 6
    runs = {r["experiment"]["strategy"]: r for r in details(client)}
    for m in ("V8-A", "V8-C", "V8-D"):
        r = runs[m]
        assert set(r["cited"]) == {1, 2} and r["routes"]["applied"]
        assert "Wrong chapter" not in r["answer"] and "Hidden answer" not in r["answer"]
        assert "Entropy measures" in r["answer"] and "Variance measures" in r["answer"]
        assert len({c["chunk_id"] for c in r["candidates"]}) == len(r["candidates"])
        for s in r["sentences"]:
            c = r["candidates"][s["ref"]-1]
            assert c["cited"] and s["text"] in c["excerpt"]
    assert runs["V8-B"]["answer"] == runs["V6-B"]["answer"]
    book = load_workbook(BytesIO(client.get(URL + "/export.xlsx").data))
    assert book["Subquestions"].max_row == 10
    assert book["Route summary"].max_row == 7
    assert client.post(URL + "/" + runs["V8-D"]["id"] + "/replay", json=dict(label="again")).status_code == 200
    replay = details(client)[0]
    assert replay["experiment"]["strategy"] == "V8-D" and replay["experiment"]["depth"] == 22
    assert set(replay["cited"]) == {1, 2}


def test_independent_calls_and_rollback(lab):
    app, client = lab
    body = payload("What is the difference between entropy and variance?")
    assert client.post(URL + "/import", json=body).status_code == 200
    r, = details(client)
    assert r["experiment"]["lookups"] == 3 and r["routes"]["applied"]
    assert [p["query"] for p in r["routes"]["steps"]] == ["entropy", "variance"]
    assert set(r["cited"]) == {1, 2}

    class Broken(Encoder):
        def similarities(self, rows, query):
            if query == "variance":
                raise ExperimentError("Test branch error")
            return super().similarities(rows, query)
    app.extensions["lab_encoder"] = Broken()
    failed = client.post(URL + "/import", json={**body, "label": "broken", "strategy": "routes"})
    assert failed.status_code == 400 and "Test branch" in failed.json["error"]
    assert len(details(client)) == 1


def test_explicit_definitions_are_unique_and_not_formula_mentions():
    branch = [dict(page=i, section="Concepts", chunk_id=str(i)) for i in range(1, 4)]
    def pick(term, *texts):
        decisions = [dict(ref=i, text=t, initial_gate="Eligible", passage_cosine=0.71)
                     for i, t in enumerate(texts, 1)]
        return _definition(term, {term}, {"decisions": decisions}, branch)
    assert pick("loss", "If the loss function is chosen as the error rate.",
                "A loss function states the penalty of choosing a wrong class.").page == 2
    assert pick("risk", "The conditional risk is given as R = x.",
                "The expected value is the conditional risk.").page == 2
    assert pick("entropy", "Entropy means uncertainty.", "Entropy refers to uncertainty.") is None
    assert pick("entropy", "Summary: entropy and probability.") is None


def test_two_anchors_replace_only_with_explicit_evidence(lab):
    app, client = lab
    with app.extensions["lab_repo"]._connect() as db:
        db.execute("UPDATE chunks SET text='Entropy means uncertainty in a distribution.' WHERE id='id1'")
        db.execute("UPDATE chunks SET text='Variance refers to dispersion around the mean.' WHERE id='id3'")
    body = payload("What is the difference between entropy and variance?", "V8-E")
    assert client.post(URL + "/import", json=body).status_code == 200
    row, = details(client)
    assert row["routes"]["reason"] == "Paired definitions"
    assert set(row["cited"]) == {1, 2}


@pytest.mark.parametrize("question", ["What does it mean?", "Compare Examples 1.1 and 9.8."])
def test_preserve_baseline_if_missing(lab, question):
    _, client = lab
    assert client.post(URL + "/import", json=payload(question, "routes")).status_code == 200
    runs = details(client)
    assert len({r["answer"] for r in runs}) == 1
    assert all(not r["routes"]["applied"] for r in runs if r["routes"])
