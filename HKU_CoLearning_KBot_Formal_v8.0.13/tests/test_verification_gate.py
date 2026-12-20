import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from common.question_verification.models import QuestionVerificationRecord
from common.models import QuizSession, db
from common.coze_transport import AgentKind
from common.question_verification.protocol import CONTENT_NOTICE, TECHNICAL_NOTICE, VerificationResult
from common.quiz_engine import FocusFact, GeneratedQuiz, build_generation_evidence
from student_app.app import create_app


@pytest.fixture
def app():
    app = create_app({"TESTING": True, "SECRET_KEY": "test-only", "APP_SECRET_KEY": "test-only",
                      "SQLALCHEMY_DATABASE_URI": "sqlite://", "COZE_ENABLED": False,
                      "QUESTION_VERIFICATION_ENABLED": True, "SEED_DEMO_TEACHER": False}, enabled_modules={"exercise"})
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def client_for(app):
    client = app.test_client()
    with client.session_transaction() as s:
        s.update(student_username="student-test", chapter_id="chapter1", chapter_label="Chapter", quiz_type="true_false", quiz_session_id="session1")
    return client


def generated():
    chunk = {"text": "Coefficients may change over time.", "source_file": "course.pdf", "page": 4, "chunk_id": "c1"}
    focus = FocusFact(chunk["text"], "f1", chunk)
    return GeneratedQuiz({"type": "true_false", "question": chunk["text"], "options": ["True", "False"],
                          "correct_index": 0, "explanation": "PRIVATE"}, "coze_quiz_agent", focus, [], "fp1", False,
                         build_generation_evidence(focus, [chunk], []))


def generated_mcq():
    item = generated()
    return replace(item, quiz={"type": "mcq", "question": "Which statement is supported?",
                               "options": ["Coefficients may change over time.", "Coefficients are always zero.",
                                           "Filters have no coefficients.", "Time never changes."],
                               "correct_index": 0, "explanation": "PRIVATE"})


@pytest.mark.parametrize("status,http,notice", [("passed", 200, None), ("pending_review", 422, CONTENT_NOTICE), ("technical_error", 503, TECHNICAL_NOTICE)])
def test_generation_gate_persists_private_record_and_releases_lock(app, status, http, notice):
    client = client_for(app)
    result = VerificationResult(status, {"evidence": [{"id": "R1", "text": "private course text"}]},
                                {"answer": "TRUE"}, "PRIVATE RAW", "error" if status == "technical_error" else "")
    with patch("student_app.blueprints.exercise.pick_question", return_value=None), patch(
        "student_app.blueprints.exercise._generate_with_recovery", return_value=(generated(), {}, True)
    ), patch("student_app.blueprints.exercise._run_verification", return_value=result):
        response = client.post("/api/exercise/generate", json={"quiz_type": "true_false"})
    assert response.status_code == http
    public = response.get_json()
    assert "PRIVATE" not in response.get_data(as_text=True)
    assert "correct_index" not in response.get_data(as_text=True)
    with app.app_context():
        row = QuestionVerificationRecord.query.one()
        assert row.status == status and "private course text" in row.request_json
        current = json.loads(db.session.get(QuizSession, "session1").current_quiz_json)
        if status == "passed":
            assert public["quiz"]["question"] == generated().quiz["question"]
            assert current["verification_record_id"] == row.id
            assert current["evidence_package"]["focus"]["text"] == generated().focus.text
        else:
            assert public["error"] == notice and "quiz" not in public
            assert current == {} and row.quiz_json


def test_legacy_cached_question_is_not_shown_or_graded_when_gate_enabled(app):
    client = client_for(app)
    old = {"quiz_id": "old", "quiz_type": "true_false", "quiz": generated().quiz,
           "topic": "topic", "from_question_bank": False}
    with app.app_context():
        db.session.add(QuizSession(id="session1", student_name="student-test", current_quiz_json=json.dumps(old)))
        db.session.commit()
    with patch("student_app.blueprints.exercise.pick_question", return_value=None), patch(
        "student_app.blueprints.exercise._generate_with_recovery", return_value=(generated(), {}, True)
    ), patch("student_app.blueprints.exercise._run_verification", return_value=VerificationResult("technical_error")):
        response = client.post("/api/exercise/generate", json={"quiz_type": "true_false"})
    assert response.status_code == 503
    assert "quiz" not in response.get_json()
    assert client.post("/api/exercise/submit", json={"quiz_id": "old", "answer": "True"}).status_code == 409


def test_missing_verifier_config_fails_closed_in_real_route(app):
    client = client_for(app)
    with patch("student_app.blueprints.exercise.pick_question", return_value=None), patch(
        "student_app.blueprints.exercise._generate_with_recovery", return_value=(generated(), {}, True)
    ):
        response = client.post("/api/exercise/generate", json={"quiz_type": "true_false"})
    assert response.status_code == 503
    with app.app_context():
        assert QuestionVerificationRecord.query.one().status == "technical_error"


def test_passed_cached_question_is_reused_without_another_model_call(app):
    client = client_for(app)
    result = VerificationResult("passed", {}, {"answer": "TRUE"})
    with patch("student_app.blueprints.exercise.pick_question", return_value=None), patch(
        "student_app.blueprints.exercise._generate_with_recovery", return_value=(generated(), {}, True)
    ), patch("student_app.blueprints.exercise._run_verification", return_value=result) as verify:
        first = client.post("/api/exercise/generate", json={"quiz_type": "true_false"})
        second = client.post("/api/exercise/generate", json={"quiz_type": "true_false"})
    assert first.status_code == second.status_code == 200
    assert first.get_json()["quiz_id"] == second.get_json()["quiz_id"]
    assert verify.call_count == 1


def test_previously_verified_slide_fragment_is_replaced_and_rechecked(app):
    client = client_for(app)
    item = generated()
    result = VerificationResult("passed", {}, {"answer": "TRUE"})
    # Simulate an older release that accepted a broken question. Keep its
    # verification digest valid so only the content check prevents reuse.
    from common.question_verification.protocol import quiz_digest

    with patch("student_app.blueprints.exercise.pick_question", return_value=None), patch(
        "student_app.blueprints.exercise._generate_with_recovery", return_value=(item, {}, True)
    ), patch("student_app.blueprints.exercise._run_verification", return_value=result) as verify:
        first = client.post("/api/exercise/generate", json={"quiz_type": "true_false"})
        assert first.status_code == 200
        with app.app_context():
            record = db.session.get(QuizSession, "session1")
            draft = json.loads(record.current_quiz_json)
            draft["quiz"]["question"] = "■ " + item.quiz["question"]
            record.current_quiz_json = json.dumps(draft)
            row = db.session.get(QuestionVerificationRecord, draft["verification_record_id"])
            row.quiz_digest = quiz_digest(draft["quiz"])
            row.quiz_json = json.dumps(draft["quiz"])
            db.session.commit()
        second = client.post("/api/exercise/generate", json={"quiz_type": "true_false"})
    assert second.status_code == 200
    assert second.get_json()["quiz_id"] != first.get_json()["quiz_id"]
    assert second.get_json()["quiz"]["question"] == item.quiz["question"]
    assert verify.call_count == 2


def test_legacy_draft_cannot_be_submitted_directly(app):
    client = client_for(app)
    with app.app_context():
        db.session.add(QuizSession(id="session1", student_name="student-test", current_quiz_json=json.dumps(
            {"quiz_id": "old", "quiz_type": "true_false", "quiz": generated().quiz})))
        db.session.commit()
    assert client.post("/api/exercise/submit", json={"quiz_id": "old", "answer": "True"}).status_code == 409


def test_teacher_bank_intentionally_skips_gate(app):
    client = client_for(app)
    hit = {"id": "bank1", "quiz": generated().quiz, "topic": "topic", "question_fingerprint": "bankfp", "citations": []}
    with patch("student_app.blueprints.exercise.pick_question", return_value=hit), patch(
        "student_app.blueprints.exercise._run_verification"
    ) as verify:
        response = client.post("/api/exercise/generate", json={"quiz_type": "true_false"})
    assert response.status_code == 200
    verify.assert_not_called()


@pytest.mark.parametrize("payload", [[], {"results": [None]}, {"results": None}])
def test_malformed_search_success_is_saved_as_technical_error_without_lock(app, payload):
    from unittest.mock import Mock
    app.config.update(QUESTION_VERIFICATION_GENERATOR_MODEL="gemini", QUESTION_VERIFICATION_MODEL="gpt",
                      QUESTION_VERIFICATION_WEB_ENABLED=True, TAVILY_API_KEY="dummy")
    router = Mock()
    router.config.side_effect = lambda kind: SimpleNamespace(configured=True, bot_id="quiz" if kind == AgentKind.QUIZ else "verify")
    router.request.return_value = SimpleNamespace(content=json.dumps({
        "schema_version": "1.2", "question_type": "mcq", "option_assessments": [
            {"id": "A", "verdict": "supported", "reason": "R1 supports this.", "evidence_ids": ["R1"]},
            {"id": "B", "verdict": "undetermined", "reason": "The evidence does not settle this.", "evidence_ids": []},
            {"id": "C", "verdict": "contradicted", "reason": "R1 contradicts this.", "evidence_ids": ["R1"]},
            {"id": "D", "verdict": "contradicted", "reason": "R1 contradicts this.", "evidence_ids": ["R1"]}],
        "assessment": "insufficient_evidence", "answer": None, "issues": ["insufficient_evidence"],
        "reason": "One option remains unresolved.", "evidence_ids": ["R1"]}))
    app.extensions["coze_agent_router"] = router
    client = client_for(app)
    with client.session_transaction() as session:
        session["quiz_current_type"] = "mcq"
    with patch("student_app.blueprints.exercise.pick_question", return_value=None), patch(
        "student_app.blueprints.exercise._generate_with_recovery", return_value=(generated_mcq(), {}, True)
    ), patch("common.question_verification.gate.verification_router", return_value=router), patch("common.question_verification.protocol.requests.post") as post:
        post.return_value.json.return_value = payload
        response = client.post("/api/exercise/generate", json={"quiz_type": "mcq"})
    assert response.status_code == 503
    assert router.request.call_count == 1
    with app.app_context():
        assert QuestionVerificationRecord.query.one().status == "technical_error"
        assert json.loads(db.session.get(QuizSession, "session1").current_quiz_json) == {}


def test_actual_verifier_path_creates_a_passed_bound_draft(app):
    from unittest.mock import Mock
    app.config.update(QUESTION_VERIFICATION_GENERATOR_MODEL="gemini", QUESTION_VERIFICATION_MODEL="gpt")
    router = Mock()
    router.config.side_effect = lambda kind: SimpleNamespace(configured=True, bot_id="quiz" if kind == AgentKind.QUIZ else "verify")
    router.request.return_value = SimpleNamespace(content=json.dumps({
        "schema_version": "1.2", "question_type": "true_false", "option_assessments": [],
        "assessment": "answerable", "answer": "TRUE", "issues": [], "reason": "R1 states the claim.", "evidence_ids": ["R1"]}))
    app.extensions["coze_agent_router"] = router
    client = client_for(app)
    with patch("student_app.blueprints.exercise.pick_question", return_value=None), patch(
        "student_app.blueprints.exercise._generate_with_recovery", return_value=(generated(), {}, True)
    ), patch("common.question_verification.gate.verification_router", return_value=router):
        response = client.post("/api/exercise/generate", json={"quiz_type": "true_false"})
    assert response.status_code == 200
    assert "PRIVATE" not in router.request.call_args.args[1]
    with app.app_context():
        row = QuestionVerificationRecord.query.one()
        assert row.status == "passed"
        assert json.loads(row.request_json)["options"] == []
        assert json.loads(row.request_json)["evidence"][0]["text"] == generated().focus.text


def test_superseded_generation_retains_audit_without_overwriting_new_owner(app):
    client = client_for(app)
    replacement = json.dumps({"status":"generating","request_id":"new-owner","started_at":1})
    def supersede(*args):
        row = db.session.get(QuizSession,"session1")
        row.current_quiz_json = replacement
        db.session.commit()
        return VerificationResult("passed", {}, {"answer":"TRUE"})
    with patch("student_app.blueprints.exercise.pick_question",return_value=None), patch(
        "student_app.blueprints.exercise._generate_with_recovery",return_value=(generated(),{},True)
    ), patch("student_app.blueprints.exercise._run_verification",side_effect=supersede):
        response = client.post("/api/exercise/generate",json={"quiz_type":"true_false"})
    assert response.status_code==409
    with app.app_context():
        assert QuestionVerificationRecord.query.count()==1
        assert db.session.get(QuizSession,"session1").current_quiz_json==replacement
