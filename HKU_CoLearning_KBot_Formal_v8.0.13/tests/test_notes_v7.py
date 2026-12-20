from io import BytesIO

from openpyxl import load_workbook
import pytest

from knowledge_service.repository import KnowledgeRepository
from student_app.app import create_app
from student_app.notes_budget import BUDGETS, budget
from student_app.notes_lab import install


@pytest.mark.parametrize("question,expected", [
    ("What is entropy?", 4),
    ("Why might unusually long sequences compress effectively?", 8),
    ("Compare entropy with variance.", 12),
    ("Explain Examples 8.1 and 8.2", 16),
])
def test_adaptive_is_question_and_score_driven(question, expected):
    high = [{"semantic_relevance": score} for score in (0.8, 0.7, 0.68, 0.6)]
    flat = [{"semantic_relevance": 0.7} for _ in range(4)]
    assert budget("V7-G", question, high, 40)[0] == expected
    assert budget("V7-G", question, flat, 40)[0] == {4: 8, 8: 12, 12: 16, 16: 24}[expected]


class LocalScores:
    def similarities(self, rows, question):
        # Some rows are outside both routes. Full chapter must still include them.
        return [0.9 - i / 25 for i in range(len(rows))], 0, 1

    def passage_scores(self, question, texts):
        return [0.7] * len(texts)


@pytest.mark.parametrize("size", [2, 30])
def test_candidate_budget_lab(tmp_path, size):
    store = KnowledgeRepository(tmp_path / "index")
    store.upload(b"Entropy measures uncertainty in a probability distribution.", "measure.txt")
    chapter = store.chapters()[0]
    with store._connect() as db:
        for i in range(1, size):
            db.execute("""INSERT INTO chunks SELECT ?, document_id, chapter_id, chapter_label,
                section_id, section_label, ?, ?, ?, ? FROM chunks WHERE chapter_id=? LIMIT 1""",
                       (f"item{i}", i+1, i, f"Unrelated information about example {i}.",
                        f"item-key{i}", chapter["id"]))
    store.upload(b"Entropy content in another class.", "different.txt")
    app = create_app(dict(TESTING=True, SECRET_KEY="test", COZE_ENABLED=False,
                          SQLALCHEMY_DATABASE_URI="sqlite:///:memory:"))
    install(app, store, "unused")
    app.extensions.update(knowledge_client=store, lab_encoder=LocalScores())
    client = app.test_client()
    with client.session_transaction() as s:
        s["student_username"] = "test"
    assert b'option value="budgets"' in client.get("/notes").data
    case = dict(id="A", category="Test", topic="entropy", question="What is entropy?",
                expected_answer="Uncertainty.", expected_pages=[1])
    body = dict(label="trial", strategy="budgets", depth=16, weight=0.42,
                dataset=dict(source_file="measure.txt", cases=[case]))
    url = "/api/notes/lab"
    batch = client.post(url + "/import", json=body).json
    assert batch["count"] == 7 and set(batch["totals"]) == set(BUDGETS)
    assert client.post(url + "/import", json=body).status_code == 400
    baseline = client.post(url + "/import", json={**body, "strategy": "V6-B"}).json
    assert baseline["count"] == 1
    records = client.get(url).json["rows"]
    runs = {r["experiment"]["strategy"]: client.get(url+"/"+r["id"]).json["row"] for r in records}
    full = [c["chunk_id"] for c in runs["V7-F"]["candidates"]]
    assert len(set(full)) == len(full) == size
    assert runs["V7-F"]["experiment"]["overflow_count"] == max(0, size - 16)
    for strategy, policy in BUDGETS.items():
        row = runs[strategy]
        config = row["experiment"]
        k = config["actual_k"]
        assert k == min(size, config["requested_k"])
        assert config["chapter_chunks"] == size and config["budget_reason"]
        assert [c["chunk_id"] for c in row["candidates"]] == full[:k]
        if isinstance(policy, int):
            assert config["requested_k"] == policy
    for key in ("answer", "cited", "pages", "decisions"):
        assert runs["V7-B"][key] == runs["V6-B"][key]
    book = load_workbook(BytesIO(client.get(url + "/export.xlsx").data))
    assert book["Candidate budgets"].max_row == 9
    assert book["Candidate budgets"]["S2"].value == 0
    assert book["Candidate budgets"]["T2"].value is None
    assert book["Ablation"]["S1"].value == "Requested K"
    assert book["Runs"]["G1"].value == "Recall@K"
    replay = client.post(url + "/" + runs["V7-G"]["id"] + "/replay", json=dict(label="again"))
    assert replay.status_code == 200
    config = client.get(url).json["rows"][0]["experiment"]
    assert (config["strategy"], config["weight"], config["depth"]) == ("V7-G", 0.42, 16)
