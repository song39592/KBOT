from io import BytesIO

from openpyxl import load_workbook
from common.models import NotesQARecord
from student_app.app import create_app
from student_app.notes_lab import install, evaluate


class Knowledge:
    def chapters(self):
        return []

    def search(self, query, chapter, limit, used):
        assert limit == 8
        chunks = [
            dict(chunk_id="a", page=12, text="A loss function states the penalty of choosing a wrong class.", relevance=.7),
            dict(chunk_id="b", page=17, text="This weighted average is called the conditional risk.", relevance=.6)]
        return dict(results=chunks, pool=chunks)


def test_lab(tmp_path):
    config = dict(TESTING=True, SECRET_KEY="test", COZE_ENABLED=False,
                  SQLALCHEMY_DATABASE_URI="sqlite:///" + str(tmp_path/"lab.db"))
    app = create_app(config)
    app.extensions["knowledge_client"] = Knowledge()
    client = app.test_client()
    url = "/api/notes/lab"
    with client.session_transaction() as s:
        s["student_username"] = "test"
    assert client.get(url).status_code == 404
    assert b"notes-lab" not in client.get("/notes").data.replace(b"8.0.13-notes-lab", b"")
    app = create_app(config)
    install(app)
    app.extensions["knowledge_client"] = Knowledge()
    client = app.test_client()
    assert client.get(url).status_code == 401
    with client.session_transaction() as s:
        s["student_username"] = "test"
    page = client.get("/notes").data
    assert b"Retrieval lab" in page
    assert page.index(b'id="notes-form"') < page.index(b'id="notes-answer"') < page.index(b'id="notes-lab"')
    for question in ["=loss and risk?", "Explain this"]:
        resp = client.post("/api/notes/ask", json=dict(topic="Classifier", chapter_id="bayes", question=question))
        assert resp.json["lab_saved"]
    entries = client.get(url).json["rows"]
    assert entries[0]["cited"] == []
    item = url + "/" + entries[1]["id"]
    run = client.get(item).json["row"]
    assert run["cited"] == [12, 17]
    assert len(run["sentences"]) == 2
    assert client.post(item+"/expected", json=dict(pages=[-1])).status_code == 400
    client.post(item+"/expected", json=dict(pages=[12,17]))
    client.post(item+"/replay", json=dict(label="Second"))
    with app.app_context():
        assert NotesQARecord.query.count() == 2
    latest = client.get(url).json["rows"][0]
    assert latest["diagnosis"] == "Exact pages"
    book = load_workbook(BytesIO(client.get(url+"/export.xlsx").data))
    assert book["Compare"].max_column == 6
    assert book["Runs"].max_row == 4
    assert book["Runs"]["B2"].data_type == "s"
    assert book["Candidates"].max_row == 7
    assert book["Overview"]["E2"].value == 1
    with client.session_transaction() as s:
        s["student_username"] = "other"
    assert client.get(item).status_code == 404
    assert client.get(url+"/export.xlsx").status_code == 404
    assert client.get(url).json["rows"] == []


def test_diagnostics():
    r = dict(candidates=[dict(page=12, cited=False)], pool=[dict(page=12),dict(page=17)])
    assert evaluate(r, [12])["diagnosis"] == "Missed at citation"
    assert evaluate(r, [17])["diagnosis"] == "Dropped before top 8"
    assert evaluate(r, [47])["diagnosis"] == "Missing from pool"
    assert evaluate(r, [])["diagnosis"] == "No citation expected"
