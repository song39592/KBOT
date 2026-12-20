from io import BytesIO

import pytest
from openpyxl import load_workbook

from common.notes_evidence import select_passages
from knowledge_service.repository import KnowledgeRepository
from student_app.app import create_app
from student_app.notes_experiment import ExactBGE, ExperimentError
from student_app.notes_lab import install
from student_app.notes_rerank import EvidenceReranker


class Scores:
    def similarities(self, rows, question):
        return [0.7] * len(rows), 0, 1

    def passage_scores(self, question, texts):
        return [0.78 if "patterns" in t else 0.48 for t in texts]


def select(q, texts, expand):
    trace = {}
    refs = [dict(reference_id=i, excerpt=t) for i, t in enumerate(texts, 1)]
    picks = select_passages(q, refs, trace, reranker=EvidenceReranker(Scores(), expand=expand))
    return [p.ref for p in picks], trace["decisions"]


def test_semantic_rescue_is_opt_in():
    texts = ["Recurring patterns correspond to periodic oscillations over time.",
             "Random samples form a sequence.", "The final value is a constant."]
    q = "Why do measurements repeat?"
    assert not select(q, texts, False)[0]
    picks, log = select(q, texts, True)
    assert picks == [1] and log[0]["recovered"] and log[0]["initial_gate"] == "No content match"
    assert not select(q, texts[:1], True)[0]  # no contrast
    assert not select(q, texts[1:] + texts[:1], True)[0]  # low chunk rank


@pytest.mark.parametrize("text", ["Exercises: Find the patterns in this example.",
                                  "What kinds of patterns might recur over time?",
                                  "Summary: recurring patterns over long time intervals"])
def test_recovery_preserves_structural_filters(text):
    picks, log = select("Why do measurements repeat?", [text, "Random noise.", "A constant."], True)
    assert not picks and not log[0]["recovered"]


def test_unseen_acronym_does_not_become_evidence():
    q = "Which LSTM parameters describe these patterns?"
    texts = ["The input parameters describe repeating patterns."]
    assert select(q, texts, False)[0] == [1]
    picks, log = select(q, texts, True)
    assert not picks and log[0]["reason"] == "Unmatched acronym"


def test_v6_rank_control_does_not_use_passage_embeddings():
    trace = {}
    select_passages("Explain entropy", [dict(reference_id=1, excerpt="Entropy measures uncertainty.")],
                    trace, reranker=EvidenceReranker(None, expand=False, semantic=False))
    decision, = trace["decisions"]
    assert decision["score"] == pytest.approx(0.5 * decision["base_score"] + 0.4)
    assert decision["semantic_delta"] == 0 and decision["passage_cosine"] is None


def test_weak_rescue_requires_no_other_eligible_passage():
    class Weak:
        def passage_scores(self, question, texts):
            return [0.53, 0.50, 0.49]
    def run(last):
        texts = ["Seasonal patterns recur at fixed time intervals.", "Random noise.", last]
        refs = [dict(reference_id=i, excerpt=t) for i, t in enumerate(texts, 1)]
        return [p.ref for p in select_passages("Why do observations repeat?", refs,
                                               reranker=EvidenceReranker(Weak(), expand=True))]
    assert run("Values fluctuate.") == [1]
    assert run("Observations repeat when a signal is periodic.") == [3]


def test_duplicate_and_complement():
    text = "Entropy measures uncertainty in a distribution."
    picks, log = select("Compare entropy and variance.", [text, text, "Variance measures dispersion."], True)
    assert picks == [1, 3] and log[1]["reason"] == "Duplicate passage"


def test_passage_cache_does_not_cache_query(monkeypatch):
    np = pytest.importorskip("numpy")
    batches = []
    def encode(texts):
        batches.append(texts)
        return np.array([[float("one" in t), float("two" in t)] for t in texts])
    model = ExactBGE("bge")
    monkeypatch.setattr(model, "encode", encode)
    assert model.passage_scores("one", ["one", "two", "one"]) == [1, 0, 1]
    assert model.passage_scores("two", ["one", "two"]) == [0, 1]
    assert list(map(len, batches)) == [3, 1]


def test_v6_import_export_replay_and_rollback(tmp_path):
    store = KnowledgeRepository(tmp_path / "index")
    store.upload(b"Entropy measures uncertainty in a distribution.", "measure.txt")
    app = create_app(dict(TESTING=True, SECRET_KEY="test", COZE_ENABLED=False,
                          SQLALCHEMY_DATABASE_URI="sqlite:///:memory:"))
    install(app, store, "unused")
    app.extensions.update(knowledge_client=store, lab_encoder=Scores())
    client = app.test_client()
    with client.session_transaction() as s:
        s["student_username"] = "test"
    case = dict(id="A", category="Direct", topic="entropy", question="What is entropy?",
                expected_answer="Uncertainty.", expected_pages=[1])
    body = dict(label="trial", strategy="evidence", depth=21, weight=0.4,
                dataset=dict(source_file="measure.txt", cases=[case]))
    url = "/api/notes/lab"
    assert b'option value="evidence"' in client.get("/notes").data
    data = client.post(url + "/import", json=body).json
    assert data["totals"] == {"V5-D": 1, "V6-R": 1, "V6-A": 1, "V6-B": 1}
    book = load_workbook(BytesIO(client.get(url + "/export.xlsx").data))
    assert len({x[12] for x in list(book["Candidates"].values)[1:]}) == 1
    assert sum(x[20] is not None for x in list(book["Decisions"].values)[1:]) == 2
    rows = client.get(url).json["rows"]
    item = next(r for r in rows if r["experiment"]["strategy"] == "V6-B")
    assert client.post(url + "/" + item["id"] + "/replay", json=dict(label="rerun")).status_code == 200
    config = client.get(url).json["rows"][0]["experiment"]
    assert (config["strategy"], config["weight"], config["depth"]) == ("V6-B", 0.4, 21)

    class Broken(Scores):
        def passage_scores(self, question, texts):
            raise ExperimentError("no model")
    app.extensions["lab_encoder"] = Broken()
    failure = client.post(url + "/import", json={**body, "label": "broken"})
    assert failure.status_code == 400 and "no model" in failure.json["error"]
    assert len(client.get(url).json["rows"]) == 5
