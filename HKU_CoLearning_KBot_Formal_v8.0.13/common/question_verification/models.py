"""Additive private audit model; does not alter teammate models."""
import uuid
from ..models import db, utcnow

class QuestionVerificationRecord(db.Model):
    """Private generation audit; never exposed as an active student question."""
    __tablename__ = "question_verification_records"
    id = db.Column(db.String(64), primary_key=True, default=lambda: uuid.uuid4().hex)
    session_id = db.Column(db.String(64), nullable=False, index=True)
    student_name = db.Column(db.String(128), nullable=False, index=True)
    question_type = db.Column(db.String(32), nullable=False)
    status = db.Column(db.String(32), nullable=False, index=True)
    quiz_digest = db.Column(db.String(64), nullable=False)
    quiz_json = db.Column(db.Text, nullable=False)
    evidence_json = db.Column(db.Text, nullable=False)
    request_json = db.Column(db.Text, nullable=False)
    response_json = db.Column(db.Text, nullable=False, default="null")
    raw_response = db.Column(db.Text, nullable=False, default="")
    error_code = db.Column(db.String(80), nullable=False, default="")
    generator_model = db.Column(db.String(160), nullable=False, default="")
    verifier_model = db.Column(db.String(160), nullable=False, default="")
    web_requested = db.Column(db.Boolean, nullable=False, default=False)
    generation_source = db.Column(db.String(32), nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

