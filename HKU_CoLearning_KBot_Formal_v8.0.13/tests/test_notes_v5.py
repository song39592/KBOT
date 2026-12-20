from collections import Counter
from io import BytesIO

import pytest
from openpyxl import load_workbook

from knowledge_service.repository import KnowledgeRepository
from student_app.app import create_app
from student_app.notes_experiment import bm25, Experiment, ExperimentError, reciprocal, ranks, STRATEGIES
from student_app.notes_lab import install


class Encoder:
    def similarities(self, rows, question):
        return [0.9 if "surprise" in row["text"] else 0.15 for row in rows], 0.1, 1.2


@pytest.fixture
def repo(tmp_path):
    store = KnowledgeRepository(tmp_path / "index")
    store.upload(b"Entropy measures uncertainty in a probability distribution.\n", "measure.txt")
    store.upload(b"Unrelated content in another chapter about entropy.", "another.txt")
    chapter = next(c for c in store.chapters() if c["source_file"] == "measure.txt")
    with store._connect() as db:
        db.execute("""INSERT INTO chunks SELECT 'extra',document_id,chapter_id,chapter_label,
          section_id,section_label,2,1,'A surprise brings unpredictable information.', 'extra-key'
          FROM chunks WHERE chapter_id=? LIMIT 1""", (chapter["id"],))
    return store, chapter


def test_bm25_and_fusion():
    corpus = [Counter("rare common".split()), Counter("common common".split())]
    assert bm25("rare common", corpus)[0] > bm25("rare common", corpus)[1]
    assert bm25("absent", corpus) == [0, 0]
    assert not bm25("empty", [])
    assert ranks([0.1, 0, 0.5, 0.5], 2) == {2: 1, 3: 2}
    assert reciprocal(1) == 1 and reciprocal(None) == 0


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_strategy_scope(repo, strategy):
    store, chapter = repo
    client = Experiment(store, Encoder(), strategy)
    result = client.search("entropy", chapter["id"], 8, {})
    chunks = result["results"]
    assert chunks and all(r["chapter_id"] == chapter["id"] for r in chunks)
    assert store.semantic_index is None
    if strategy in ("V4", "V5-A"):
        assert [r["page"] for r in chunks] == [1]
        assert client.audit()["embedding_ms"] == 0
    if strategy == "V5-B":
        assert chunks[0]["page"] == 2 and chunks[0]["bm25"] is None
    if strategy == "V5-C":
        assert result["retrieval_fusion"] == "weighted-rrf"
    if strategy == "V5-D":
        assert chunks[0]["page"] == 1
        assert chunks[0]["rrf_relevance"] == pytest.approx((1 + 61/62) / 2)
        assert chunks[1]["sparse_rank"] is None and chunks[1]["rrf_relevance"] == 0.5


def test_lab_batch_and_rollback(repo):
    store, chapter = repo
    app = create_app(dict(TESTING=True, SECRET_KEY="test", COZE_ENABLED=False,
                          SQLALCHEMY_DATABASE_URI="sqlite:///:memory:"))
    install(app, store, "unused")
    app.extensions.update(knowledge_client=store, lab_encoder=Encoder())
    client = app.test_client()
    with client.session_transaction() as s:
        s["student_username"] = "test"
    case = dict(id="A01", category="Direct", topic="entropy", question="What is entropy?",
                expected_answer="It measures uncertainty.", expected_pages=[1])
    body = dict(label="trial", strategy="all", dataset=dict(source_file=chapter["source_file"], cases=[case]))
    url = "/api/notes/lab"
    for bad in (dict(strategy="bad"), dict(weight=2), dict(depth=2)):
        assert client.post(url + "/import", json={**body, **bad}).status_code == 400
    data = client.post(url + "/import", json=body).json
    assert data["count"] == 5 and len(data["groups"]) == 5
    assert client.post(url + "/import", json=body).status_code == 400
    book = load_workbook(BytesIO(client.get(url + "/export.xlsx").data))
    assert book["Ablation"].max_row == 6 and book["Compare"].max_column == 9
    assert set(row[2] for row in list(book["Ablation"].values)[1:]) == set(STRATEGIES)
    rows = client.get(url).json["rows"]
    item = next(r for r in rows if r["experiment"]["strategy"] == "V5-D")
    assert client.post(url + "/" + item["id"] + "/replay", json=dict(label="re-run")).status_code == 200
    assert client.get(url).json["rows"][0]["experiment"]["strategy"] == "V5-D"

    class FailSecond:
        calls = 0
        def similarities(self, rows, query):
            self.calls += 1
            if self.calls > 1:
                raise ExperimentError("BGE unavailable")
            return Encoder().similarities(rows, query)

    app.extensions["lab_encoder"] = FailSecond()
    failed = client.post(url + "/import", json={**body, "label": "failed"})
    assert failed.status_code == 400 and "BGE" in failed.json["error"]
    assert len(client.get(url).json["rows"]) == 6
