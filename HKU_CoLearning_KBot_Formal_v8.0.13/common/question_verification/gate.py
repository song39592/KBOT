"""Application adapter: configuration, private persistence and draft binding."""
import json
import uuid
from flask import current_app
from ..models import db
from .models import QuestionVerificationRecord
from .protocol import SUPPORTED_TYPES, quiz_digest, search_web_evidence, verify_question
from .transport import VerificationRouter

def verification_required(draft):
    return (bool(current_app.config.get("QUESTION_VERIFICATION_ENABLED"))
            and draft.get("quiz_type") in SUPPORTED_TYPES and not draft.get("from_question_bank"))

def verified_draft(record, draft):
    if not verification_required(draft):
        return True
    row = db.session.get(QuestionVerificationRecord, draft.get("verification_record_id") or "")
    return bool(row and row.status == "passed" and row.session_id == record.id
                and row.quiz_digest == quiz_digest(draft.get("quiz", {}))
                and row.generator_model == current_app.config.get("QUESTION_VERIFICATION_GENERATOR_MODEL", "")
                and row.verifier_model == current_app.config.get("QUESTION_VERIFICATION_MODEL", "")
                and row.web_requested == bool(current_app.config.get("QUESTION_VERIFICATION_WEB_ENABLED")))

def verification_router(generator_router):
    # Cache only by actual in-memory configuration; never serialize credentials.
    keys = ("COZE_ENABLED", "COZE_API_BASE", "COZE_TOKEN", "COZE_VERIFICATION_TOKEN",
            "COZE_VERIFICATION_BOT_ID", "COZE_VERIFICATION_TIMEOUT")
    signature = tuple(current_app.config.get(key) for key in keys)
    previous = current_app.extensions.get("question_verification_router")
    if previous is None or previous[0] != signature or previous[1].generator_router is not generator_router:
        previous = (signature, VerificationRouter(generator_router, current_app.config))
        current_app.extensions["question_verification_router"] = previous
    return previous[1]

def run_verification(generated, request_id, generator_router, user_id):
    web_search = None
    if current_app.config.get("QUESTION_VERIFICATION_WEB_ENABLED"):
        web_search = lambda quiz: search_web_evidence(
            quiz, current_app.config.get("TAVILY_API_KEY", ""),
            timeout=current_app.config.get("VERIFICATION_WEB_TIMEOUT", 12))
    return verify_question(
        generated.quiz, getattr(generated, "evidence_package", {}), verification_router(generator_router),
        user_id, request_id,
        generator_model=current_app.config.get("QUESTION_VERIFICATION_GENERATOR_MODEL", ""),
        verifier_model=current_app.config.get("QUESTION_VERIFICATION_MODEL", ""), web_search=web_search)

def save_verification(generated, result, session_id, student_name, *, identifier=None):
    identifier = identifier or uuid.uuid4().hex
    db.session.add(QuestionVerificationRecord(
        id=identifier, session_id=session_id, student_name=student_name,
        question_type=generated.quiz["type"], status=result.status, quiz_digest=quiz_digest(generated.quiz),
        quiz_json=json.dumps(generated.quiz, ensure_ascii=False),
        evidence_json=json.dumps(getattr(generated, "evidence_package", {}), ensure_ascii=False),
        request_json=json.dumps(result.request, ensure_ascii=False),
        response_json=json.dumps(result.response, ensure_ascii=False), raw_response=result.raw_response,
        error_code=result.error_code,
        generator_model=current_app.config.get("QUESTION_VERIFICATION_GENERATOR_MODEL", ""),
        verifier_model=current_app.config.get("QUESTION_VERIFICATION_MODEL", ""),
        web_requested=bool(current_app.config.get("QUESTION_VERIFICATION_WEB_ENABLED")),
        generation_source=generated.generation_source))
    return identifier  # Commit together with the exercise claim/draft transaction.
