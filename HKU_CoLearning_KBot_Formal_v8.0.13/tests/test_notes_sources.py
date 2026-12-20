"""Student PDF links reuse the authorized, record-scoped source endpoint."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

from common.models import NotesQARecord, db
from student_app.app import create_app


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
