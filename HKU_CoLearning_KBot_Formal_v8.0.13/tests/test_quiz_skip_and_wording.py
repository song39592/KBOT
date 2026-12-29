import json
import pytest

from common.models import QuizSession, StudentQARecord, db
from common.quiz_engine import QUIZ_TYPES, generate_quiz, validate_grounding, QuizValidationError
from student_app.app import create_app


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "SECRET_KEY": "test", "QUESTION_VERIFICATION_ENABLED": False,
                       "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'quiz.db'}"})


def start(app, kind, *, failed=False):
    client = app.test_client()
    with client.session_transaction() as state:
        state.update(student_username="student", quiz_session_id="s", quiz_current_type=kind,
                     chapter_id="c", quiz_topic="GPS")
    with app.app_context():
        record = QuizSession(id="s", student_name="student")
        if failed:
            record.generation_failures_json = json.dumps({kind: {"skippable": True}})
        else:
            record.current_quiz_json = json.dumps({"quiz_id": "q", "quiz_type": kind,
                "quiz": {"type": kind, "question": "How does GPS determine position?",
                         **({"options": list("ABCDE")} if kind == "mcq" else {})}})
        db.session.add(record)
        db.session.commit()
    return client


@pytest.mark.parametrize("kind", QUIZ_TYPES)
def test_voluntary_skip(app, kind):
    client = start(app, kind)
    payload = {"quiz_id": "q", "quiz_type": kind}
    response = client.post("/api/exercise/skip", json=payload)
    assert response.status_code == 200
    data = response.get_json()
    assert data["next_type"] == kind and not data["completed"]
    assert data["redirect"].endswith(f"{kind}?autogenerate=1")
    with client.session_transaction() as state:
        assert state["quiz_topic"] == "GPS"
    assert client.post("/api/exercise/skip", json=payload).status_code == 409
    assert client.post("/api/exercise/submit", json={"quiz_id": "q", "answer": "0"}).status_code == 409
    with app.app_context():
        record = db.session.get(QuizSession, "s")
        assert json.loads(record.current_quiz_json) == {}
        audit, = json.loads(record.skipped_types_json)
        assert audit["reason"] == "student_skipped" and audit["quiz_id"] == "q"
        assert StudentQARecord.query.count() == 0


def test_skip_requires_current_unanswered_draft(app):
    client = start(app, "mcq")
    for body in ({}, {"quiz_id": "old"}, {"quiz_id": "q", "answer": 0},
                 {"quiz_id": "q", "quiz_type": "matching"}):
        assert client.post("/api/exercise/skip", json={"quiz_type": "mcq", **body}).status_code == 409
    assert client.post("/api/exercise/skip", json={"quiz_type": "mcq", "quiz_id": "q"}).status_code == 200


def fail_again(app, kind):
    with app.app_context():
        record = db.session.get(QuizSession, "s")
        record.generation_failures_json = json.dumps({kind: {"skippable": True}})
        db.session.commit()


@pytest.mark.parametrize("kind", QUIZ_TYPES)
def test_failed_question_skip_stays_on_type_until_third_failure(app, kind):
    client = start(app, kind, failed=True)
    for _ in range(2):
        data = client.post("/api/exercise/skip", json={"quiz_type": kind}).get_json()
        assert data["next_type"] == kind and not data["completed"]
        fail_again(app, kind)
    data = client.post("/api/exercise/skip", json={"quiz_type": kind}).get_json()
    if kind == "short_answer":
        assert data["completed"] and "/history" in data["redirect"]
    else:
        assert data["next_type"] == QUIZ_TYPES[QUIZ_TYPES.index(kind) + 1]


def test_a_served_question_resets_the_failure_count(app):
    client = start(app, "mcq", failed=True)
    with app.app_context():
        record = db.session.get(QuizSession, "s")
        record.skipped_types_json = json.dumps([
            {"quiz_type": "mcq"}, {"quiz_type": "mcq"}, {"quiz_type": "mcq", "quiz_id": "q"}])
        db.session.commit()
    assert client.post("/api/exercise/skip", json={"quiz_type": "mcq"}).get_json()["next_type"] == "mcq"


@pytest.mark.parametrize("stem", ["How does it work?", "Which signal is shown in the diagram below?",
                                  "How does the the receiver work?", "GPS provides services such as."])
def test_unclear_stems(stem):
    with pytest.raises(QuizValidationError, match="incomplete or needs context"):
        validate_grounding({"type": "mcq", "question": stem}, [], [])


def test_choose_another_fact_without_calling_agent(monkeypatch):
    monkeypatch.setattr("common.quiz_engine._true_false_target", lambda *args: 0)
    bad = "It uses satellite signals to determine the location of a receiver."
    good = "GPS uses satellite signals to determine the location of a receiver."
    chunk = {"text": bad + " " + good, "facts": [{"text": bad, "fact_key": "bad"},
                                                  {"text": good, "fact_key": "good"}]}
    result = generate_quiz("true_false", "", {"results": [chunk]}, [], {}, None, "student", allow_agent=False)
    assert result.focus.text == good
    assert "GPS" in result.quiz["question"]


def test_ambiguous_agent_stem_replaced_before_display(monkeypatch):
    from common import quiz_engine
    from common.coze_transport import AgentKind
    from tests.test_core import StaticRouter

    fact = "GPS uses satellite signals to determine the location of a receiver."
    chunk = {"text": fact, "facts": [{"fact_key": "gps", "text": fact}]}
    monkeypatch.setattr(quiz_engine, "coze_quiz_types", lambda: {"true_false"})
    monkeypatch.setattr(quiz_engine, "_true_false_target", lambda *args: 0)
    agent = StaticRouter(AgentKind.QUIZ, json.dumps({
        "type": "true_false", "question": fact.replace("GPS", "It"),
        "options": ["True", "False"], "correct_index": 0, "explanation": fact,
    }))
    result = generate_quiz("true_false", "GPS", {"results": [chunk]}, [], {}, agent, "student")
    assert result.generation_source == "local_fallback"
    assert result.quiz["question"] == fact


@pytest.mark.parametrize("stem", [
    "➢ Try to use MCP as middleman in handling task ➢ write your own python codes granting specific assess rights.",
    "Try to use MCP as middleman in handling task.",
])
def test_slide_instructions_are_not_true_false_statements(stem):
    with pytest.raises(QuizValidationError):
        validate_grounding({"type": "true_false", "question": stem, "correct_index": 0,
                            "explanation": stem}, [{"text": stem}], [])
