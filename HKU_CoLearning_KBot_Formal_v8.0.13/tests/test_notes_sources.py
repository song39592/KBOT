"""Student PDF links reuse the authorized, record-scoped source endpoint."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

from common.models import NotesQARecord, db
from student_app.app import create_app


def test_notes_accepts_a_full_question_without_a_knowledge_point(monkeypatch):
    app = create_app(dict(TESTING=True, COZE_ENABLED=False, SECRET_KEY="test",
                          SQLALCHEMY_DATABASE_URI="sqlite:///:memory:"))
    client = app.test_client()
    app.extensions["knowledge_client"] = Mock()
    app.extensions["knowledge_client"].chapters.return_value = []
    with client.session_transaction() as session:
        session["student_username"] = "alice"
    page = client.get("/notes").get_data(as_text=True)
    assert "Knowledge point (optional)" in page
    assert "required" not in page.split('id="notes_topic"', 1)[1].split(">", 1)[0]
    answer = Mock(return_value=(dict(answer="A sample.", citations=[], insufficient_information=False,
                                     answering_source="local_fallback", evidence_status="partial",
                                     evidence_message="", missing_information=[], clarification_question=""), "V10"))
    monkeypatch.setattr("student_app.blueprints.notes.student_answer", answer)
    question = "How can we forecast the future values of several related time series using a vector autoregressive model with multiple lags?"
    assert len(question) > 120
    for topic in (None, "  ", "VAR"):
        body = dict(question=question, chapter_id="ch6")
        if topic is not None:
            body["topic"] = topic
        assert client.post("/api/notes/ask", json=body).status_code == 200
        assert answer.call_args.args[0] == question
        assert answer.call_args.args[2] == ("var" if topic == "VAR" else "general")
    body = dict(question="Hi", chapter_id="ch6")
    assert "3 to 1000" in client.post("/api/notes/ask", json=body).get_json()["error"]
    body.update(question=question, topic="x" * 121)
    assert client.post("/api/notes/ask", json=body).status_code == 400
    assert answer.call_count == 3


def test_sources_precede_answer_and_open_the_owned_pdf():
    app = create_app(dict(TESTING=True, COZE_ENABLED=False, SECRET_KEY="test",
                          SQLALCHEMY_DATABASE_URI="sqlite:///:memory:"))
    client = app.test_client()
    knowledge = Mock(base_url="http://knowledge", timeout=5)
    knowledge.chapters.return_value = []
    knowledge.session.get.return_value = SimpleNamespace(
        status_code=200, content=b"%PDF-test",
        headers={"Content-Type": "application/pdf", "Content-Disposition": "inline"},
    )
    app.extensions["knowledge_client"] = knowledge
    refs = [dict(reference_id=5, document_id="demo", source_file="lecture.pdf",
                 page=22, section="Welch", excerpt="An excerpt")]
    with app.app_context():
        db.session.add(NotesQARecord(id="sample", student_name="alice", question="Why?",
                                    answer="An excerpt", citations_json=json.dumps(refs)))
        db.session.commit()

    with client.session_transaction() as session:
        session["student_username"] = "alice"
    page = client.get("/notes", headers={"X-Forwarded-Prefix": "/student"}).get_data(as_text=True)
    assert 'data-notes-url="/student/notes"' in page
    assert page.index('id="notes-citations"') < page.index('id="notes-explanation"') < page.index('id="notes-feedback"')
    assert page.index('id="notes-explanation"') < page.index('id="notes-coverage"') < page.index('id="notes-web-result"')
    assert page.index('id="notes-web-result"') < page.index('id="notes-feedback"')
    assert 'aria-labelledby="notes-web-title"' in page and "Web Search" in page
    assert 'id="notes-check"' not in page and 'aria-controls="notes-web-result"' not in page
    assert "View course sources & highlighted excerpts" not in page
    assert "/student/static/notes_answer.js" in page

    url = "/notes/sample/reference/5?download=1"
    response = client.get(url)
    assert response.data == b"%PDF-test"
    assert response.mimetype == "application/pdf"
    assert response.headers["Content-Disposition"] == "inline"
    assert knowledge.session.get.call_args.args[0] == "http://knowledge/api/documents/demo/file"
    assert client.get("/notes/sample/reference/1?download=1").status_code == 404
    with client.session_transaction() as session:
        session["student_username"] = "someone-else"
    assert client.get(url).status_code == 404
    knowledge.session.get.assert_called_once()
