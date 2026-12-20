"""Server lab integration with an authenticated student and a separate knowledge process API."""
import pytest

from common.models import User, db
from student_app.app import create_app
from tests.test_notes_student_v9 import ASK, services

LAB = "/api/notes/lab"


def test_mysql_lab_schema():
    from sqlalchemy.dialects import mysql
    from sqlalchemy.schema import CreateTable, CreateIndex
    from student_app.notes_lab import server_runs
    dialect = mysql.dialect()
    ddl = str(CreateTable(server_runs).compile(dialect=dialect))
    assert "AUTO_INCREMENT" in ddl and "payload LONGTEXT" in ddl and "utf8mb4" in ddl
    assert all("owner" in str(CreateIndex(idx).compile(dialect=dialect)) for idx in server_runs.indexes)


@pytest.mark.parametrize("strategy", ["V9", "V10", "V11"])
def test_server_lab(services, strategy):
    knowledge, original, _, question = services
    internal = knowledge.test_client()
    endpoint = "/api/notes/lab-evidence"
    assert internal.post(endpoint, json={}).status_code == 404
    knowledge.config["NOTES_LAB_USER_IDS"] = "1,3"
    assert internal.post(endpoint, json={}).status_code == 401
    app = create_app(dict(TESTING=True, SECRET_KEY="test", COZE_ENABLED=False,
                          NOTES_STRATEGY=strategy,
                          KNOWLEDGE_SERVICE_URL=original.config["KNOWLEDGE_SERVICE_URL"],
                          KNOWLEDGE_READ_KEY="read", NOTES_LAB_USER_IDS="1,3",
                          SQLALCHEMY_DATABASE_URI="sqlite:///:memory:"))
    with app.app_context():
        for i, name in enumerate(["alice", "bob", "eve"], 1):
            user = User(id=i, username=name, name=name, role="student")
            user.set_password("TestPass1!")
            db.session.add(user)
        db.session.commit()
    client = app.test_client()
    assert client.get(LAB).status_code == 401
    with client.session_transaction() as old_session:
        old_session["student_username"] = "alice"
    assert client.get(LAB).status_code == 403

    def login(name):
        assert client.post("/login", json=dict(username=name, password="TestPass1!")).json["ok"]

    login("bob")
    assert b"Retrieval lab" not in client.get("/notes").data
    assert client.get(LAB).status_code == client.get(LAB + "/export.xlsx").status_code == 403
    assert client.post(LAB + "/import", json={}).status_code == 403
    ordinary = client.post(ASK, json=question).json
    assert ordinary["retrieval_strategy"] == strategy and "lab_saved" not in ordinary
    login("alice")
    page = client.get("/notes", headers={"X-Forwarded-Prefix": "/student"}).data
    assert b'data-endpoint="/student/api/notes/lab"' in page
    assert f'option value="{strategy}" selected'.encode() in page
    assert page.index(b'id="notes-answer"') < page.index(b'id="notes-lab"')
    assert client.get(LAB).json["rows"] == []
    manual = client.post(ASK, json=question).json
    assert manual["retrieval_strategy"] == strategy and manual["lab_saved"]
    assert manual["citations"] == ordinary["citations"]
    item = LAB + "/" + manual["record_id"]
    assert client.get(item).json["row"]["experiment"]["strategy"] == strategy
    assert client.post(item + "/expected", json=dict(pages=[1, 2])).json["ok"]
    replay = client.post(item + "/replay", json=dict(label="repeat")).json
    assert client.get(LAB + "/" + replay["id"]).json["row"]["expected"] == [1, 2]
    case = dict(id="Q01", category="comparison", expected_pages=[1],
                expected_answer="Entropy measures uncertainty.", topic="Entropy",
                question="What does entropy measure?")
    dataset = dict(source_file="measure.txt", cases=[case])
    # The synthetic encoder has no MiniLM model. Use the same numbered pair as
    # the student path to exercise the comparison with explicit anchors.
    for mode in ("pages", "all", "evidence", "budgets", "routes", "review"):
        if mode == "review":
            case["question"] = question["question"]
        response = client.post(LAB + "/import", json=dict(label=mode, strategy=mode, dataset=dataset))
        assert response.status_code == 200, response.json
    assert client.get(LAB + "/export.xlsx").data.startswith(b"PK")
    with app.app_context():
        db.session.get(User, 1).role = "teacher"
        db.session.commit()
    assert client.get(LAB).status_code == 403
    login("eve")
    assert client.get(LAB).json["rows"] == []
    assert client.get(item).status_code == 404
    assert client.post(item + "/replay", json=dict(label="other")).status_code == 404
