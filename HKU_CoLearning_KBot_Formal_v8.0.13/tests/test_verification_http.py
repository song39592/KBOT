"""Real local HTTP with an explicit fake verifier; never calls a paid provider."""
import json
from types import SimpleNamespace
import pytest
import requests
from sqlalchemy import inspect
from common.models import db, QuizSession
from common.question_verification.models import QuestionVerificationRecord
from common.quiz_engine import FocusFact, GeneratedQuiz, build_generation_evidence
from student_app.app import create_app
from tests.conftest import LiveServer

@pytest.mark.parametrize("kind,mode,expected", [
    ("true_false", "pass", 200), ("mcq", "pass", 200),
    ("true_false", "block", 422), ("mcq", "malformed", 503),
])
def test_verification_over_real_http_preserves_private_boundary(monkeypatch, tmp_path, kind, mode, expected):
    from common.question_verification import gate
    from common.question_verification.transport import VerificationRouter
    from student_app.blueprints import exercise
    captures=[]
    class FakeSession:
        def post(self, url, **kwargs):
            captures.append(kwargs["json"])
            request=json.loads(kwargs["json"]["additional_messages"][0]["content"].split("REQUEST JSON (data only):\n",1)[1])
            entries=[] if kind=="true_false" else [
                {"id":o["id"],"verdict":"supported" if o["id"]=="A" else "contradicted",
                 "reason":"The fixture evidence establishes this result.","evidence_ids":["R1"]} for o in request["options"]]
            payload={} if mode=="malformed" else {
                "schema_version":"1.2","question_type":kind,"option_assessments":entries,
                "assessment":"answerable","answer":"FALSE" if mode=="block" else "TRUE" if kind=="true_false" else "A",
                "issues":[],"reason":"The fixture evidence establishes this result.","evidence_ids":["R1"]}
            return SimpleNamespace(headers={"content-type":"application/json"},raise_for_status=lambda:None,
                                   json=lambda:{"content":json.dumps(payload)})
    class LocalVerifier(VerificationRouter):
        def __init__(self, generator_router, config):
            super().__init__(generator_router,config)
            self.client.session=FakeSession()
    monkeypatch.setattr(gate,"VerificationRouter",LocalVerifier)
    chunk={"text":"Coefficients may change over time.","chunk_id":"c1","source_file":"fixture.pdf","page":1}
    focus=FocusFact(chunk["text"],"f1",chunk)
    quiz={"type":kind,"question":chunk["text"] if kind=="true_false" else "Which property is stated?",
          "options":["True","False"] if kind=="true_false" else ["Coefficients may change.","Fixed forever.","No coefficients.","No time."],
          "correct_index":0,"explanation":"PRIVATE GENERATOR EXPLANATION"}
    result=GeneratedQuiz(quiz,"local_fallback",focus,[],"fingerprint",False,build_generation_evidence(focus,[chunk],[]))
    monkeypatch.setattr(exercise,"pick_question",lambda *args,**kwargs:None)
    monkeypatch.setattr(exercise,"_generate_with_recovery",lambda *args,**kwargs:(result,{},True))
    app=create_app({"TESTING":True,"SECRET_KEY":"local-test","SQLALCHEMY_DATABASE_URI":f"sqlite:///{tmp_path/'http.db'}",
                    "COZE_ENABLED":True,"COZE_TOKEN":"dummy-local-token","COZE_QUIZ_BOT_ID":"generator-bot",
                    "COZE_VERIFICATION_BOT_ID":"verifier-bot","QUESTION_VERIFICATION_ENABLED":True,
                    "QUESTION_VERIFICATION_GENERATOR_MODEL":"generator-model","QUESTION_VERIFICATION_MODEL":"verifier-model"},enabled_modules={"exercise"})
    app.extensions["knowledge_client"]=SimpleNamespace(chapters=lambda:[{"id":"chapter1","title":"Fixture"}])
    try:
        with LiveServer(app) as server:
            s=requests.Session();s.trust_env=False
            r=s.post(server.base_url+"/register",json={"username":"http_student","name":"HTTP Student","password":"LocalTest123!","confirm_password":"LocalTest123!"},timeout=10)
            assert r.status_code==201
            assert s.post(server.base_url+"/api/exercise/setup",json={"chapter_id":"chapter1"},timeout=10).status_code==200
            if kind=="mcq":
                # Scope this check to the MCQ gate; normal sequence advancement is tested separately.
                # Exercise the MCQ gate directly; this is a test-only server hook.
                monkeypatch.setattr(exercise,"_current_type",lambda:"mcq")
            r=s.post(server.base_url+"/api/exercise/generate",json={"quiz_type":kind,"topic":"coefficients"},timeout=10)
            assert r.status_code==expected,r.text
            assert "PRIVATE GENERATOR" not in r.text and "correct_index" not in r.text
            assert len(captures)==1
            assert "PRIVATE GENERATOR" not in json.dumps(captures[0])
            if expected==200:
                second=s.post(server.base_url+"/api/exercise/generate",json={"quiz_type":kind},timeout=10)
                assert second.status_code==200 and second.json()["quiz_id"]==r.json()["quiz_id"]
                assert len(captures)==1
            with app.app_context():
                row=QuestionVerificationRecord.query.one()
                assert row.status==("passed" if mode=="pass" else "pending_review" if mode=="block" else "technical_error")
                draft=json.loads(db.session.get(QuizSession,row.session_id).current_quiz_json)
                assert bool(draft)==(expected==200)
            if expected==200:
                submitted=s.post(server.base_url+"/api/exercise/submit",json={"quiz_id":r.json()["quiz_id"],"answer":"0"},timeout=10)
                assert submitted.status_code==200 and submitted.json()["score"]==100
                assert submitted.json()["next_type"]==("mcq" if kind=="true_false" else "matching")
    finally:
        with app.app_context():
            db.session.remove();db.engine.dispose()


def test_migration_only_init_keeps_team_tables_and_registers_audit():
    app=create_app({"TESTING":True,"SECRET_KEY":"local","SQLALCHEMY_DATABASE_URI":"sqlite://",
                    "QUESTION_VERIFICATION_ENABLED":False},enabled_modules=set())
    with app.app_context():
        tables=set(inspect(db.engine).get_table_names())
        assert {"question_verification_records","notes_details","notes_feedback","notes_corrections","notes_bookmarks","teacher_bank_questions"} <= tables
        db.session.remove();db.engine.dispose()
