"""Exercise the actual student endpoint with the lab disabled and two services."""
import json
from types import SimpleNamespace

import pytest

from common.coze_transport import CozeTransportError
from common.models import NotesDetail, NotesQARecord, db
from common.notes_engine import answer_notes
from knowledge_service.app import create_app as knowledge_app
from student_app.app import create_app
from student_app.notes_experiment import ExperimentError
from tests.conftest import LiveServer
from tests.test_notes_v8 import Encoder, lab, details


ASK = "/api/notes/ask"
QUESTION = "Compare Examples 2.1 and 2.2."


@pytest.fixture
def services(tmp_path):
    knowledge = knowledge_app(dict(TESTING=True, KNOWLEDGE_DATA_DIR=str(tmp_path / "kb"),
                                   KNOWLEDGE_READ_KEY="read"))
    knowledge.extensions["notes_encoder"] = Encoder()
    repo = knowledge.extensions["knowledge_repository"]
    repo.upload(b"Example 2.1. Answer: Entropy measures uncertainty in a distribution.", "measure.txt")
    chapter = repo.chapters()[0]["id"]
    with repo._connect() as connection:
        connection.execute("""INSERT INTO chunks SELECT 'id2',document_id,chapter_id,chapter_label,
            section_id,section_label,2,1,'Example 2.2. Answer: Variance measures dispersion around the mean.',
            'second-key' FROM chunks LIMIT 1""")
    repo.upload(b"Example 2.1. Answer: Other chapter must remain isolated.", "another.txt")
    with LiveServer(knowledge) as server:
        student = create_app(dict(TESTING=True, COZE_ENABLED=False, SECRET_KEY="test",
                                  KNOWLEDGE_SERVICE_URL=server.base_url, KNOWLEDGE_READ_KEY="read",
                                  SQLALCHEMY_DATABASE_URI="sqlite:///:memory:"))
        client = student.test_client()
        with client.session_transaction() as login:
            login["student_username"] = "alice"
        yield knowledge, student, client, dict(chapter_id=chapter, question=QUESTION, topic="general")


def test_student_v9_access_history_and_source(services):
    knowledge, student, client, payload = services
    student.config["NOTES_STRATEGY"] = "V9"
    assert knowledge.test_client().post("/api/notes/evidence", json=payload).status_code == 401
    assert student.test_client().post(ASK, json=payload).status_code == 401
    assert client.get("/api/notes/lab").status_code == 404
    data = client.post(ASK, json={**payload, "strategy": "V4"}).json
    assert data["retrieval_strategy"] == "V9"
    assert {r["page"] for r in data["citations"]} == {1, 2}
    assert "Other chapter" not in data["answer"]
    assert all(r["document_id"] == payload["chapter_id"].split(":")[0] for r in data["citations"])
    with student.app_context():
        record = db.session.get(NotesQARecord, data["record_id"])
        assert json.loads(record.citations_json) == data["citations"]
        assert json.loads(db.session.get(NotesDetail, record.id).sections_json) == data["sections"]
    ref = next(r for r in data["citations"] if r["page"] == 1)
    link = f"/notes/{data['record_id']}/reference/{ref['reference_id']}"
    assert b"Entropy" in client.get(link).data
    with client.session_transaction() as login:
        login["student_username"] = "bob"
    assert client.get(link).status_code == 404


@pytest.mark.parametrize("mode", ["complete", "missing", "error", "invalid"])
def test_coze_can_explain_but_cannot_replace_pages(services, mode):
    _, student, client, payload = services
    local = client.post(ASK, json=payload).json
    ids = [r["reference_id"] for r in local["citations"]]
    called = []

    def request(kind, prompt, user_id):
        called.append(user_id)
        assert "Other chapter" not in prompt
        assert all(f"[Reference {i}]" in prompt for i in ids)
        if mode == "error":
            raise CozeTransportError("Unavailable")
        refs = ids if mode == "complete" else ids[:1] if mode == "missing" else [999]
        return SimpleNamespace(content=json.dumps(dict(evidence_status="partial", sections=[
            dict(kind="course", text="Generated explanation", reference_ids=refs)])))

    student.extensions["coze_agent_router"] = SimpleNamespace(
        config=lambda _: SimpleNamespace(configured=True), request=request)
    response = client.post(ASK, json=payload).json
    assert called == ["alice"]
    assert response["citations"] == local["citations"]
    if mode == "complete":
        assert "Generated explanation" in response["answer"]
    else:
        assert response["answer"] == local["answer"]
    clarify = client.post(ASK, json={**payload, "question": "Explain this"}).json
    assert clarify["evidence_status"] == "clarify" and not clarify["citations"]
    assert called == ["alice"]


def test_generated_acronym_transposition_keeps_verified_explanation():
    evidence = dict(answer="DNS means Domain Name System.", citations=[
        dict(reference_id=4, source_file="network.txt", chapter="Networks",
             section="Names", page=12, excerpt="DNS means Domain Name System.")])
    response = dict(evidence_status="partial", sections=[
        dict(kind="course", text="DSN is a data source name.", reference_ids=[4])])
    router = SimpleNamespace(config=lambda _: SimpleNamespace(configured=True),
                             request=lambda *_: SimpleNamespace(content=json.dumps(response)))
    assert answer_notes("What is DNS?", [], router, "alice", verified=evidence) == evidence


def test_unavailable_encoder_uses_explicit_fallback(services):
    knowledge, _, client, payload = services

    class Broken(Encoder):
        def similarities(self, rows, question):
            raise ExperimentError("No weights")

    knowledge.extensions["notes_encoder"] = Broken()
    data = client.post(ASK, json={**payload, "question": "What does entropy measure?"}).json
    assert data["ok"] and data["retrieval_strategy"] == "V4-fallback"
    assert "No weights" not in str(data)


def test_manual_ask_records_v9_in_lab(lab):
    app, client = lab
    app.config["NOTES_STRATEGY"] = "V9"
    chapter = next(c for c in app.extensions["lab_repo"].chapters() if c["source_file"] == "chapter.txt")
    data = client.post(ASK, json=dict(chapter_id=chapter["id"], topic="general",
                                      question="Compare Examples 1.1 and 1.2.")).json
    assert data["retrieval_strategy"] == "V9" and data["lab_saved"]
    row, = details(client)
    assert row["experiment"]["strategy"] == "V9"
    assert set(row["cited"]) == {1, 2}
