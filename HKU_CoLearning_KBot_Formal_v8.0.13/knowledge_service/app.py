from __future__ import annotations

# Support both recommended module startup (python -m package.run) and
# VS Code/direct-file startup (python package/app.py) on Windows.
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import hmac

from flask import send_file, abort, Flask, jsonify, request
from werkzeug.utils import secure_filename

from common.config import apply_overrides, env, env_bool, env_float, env_int, resolve_path
from knowledge_service.chroma_index import ChromaKnowledgeIndex
from knowledge_service.repository import KnowledgeRepository
from student_app.notes_experiment import ExactBGE, Experiment, ExperimentError
from student_app.notes_retrieval import retrieve_answer, v9_evidence


BUILD_VERSION = "knowledge-service-8.0.13"


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    config = {
        "KNOWLEDGE_DATA_DIR": str(resolve_path(env("KNOWLEDGE_DATA_DIR", "data/knowledge"))),
        "KNOWLEDGE_ADMIN_KEY": (env("KNOWLEDGE_ADMIN_KEY") or "local-admin-key-change-before-deployment"),
        "KNOWLEDGE_READ_KEY": (env("KNOWLEDGE_READ_KEY") or "local-read-key-change-before-deployment"),
        "MAX_CONTENT_LENGTH": env_int("MAX_UPLOAD_SIZE_MB", 50, 1, 250) * 1024 * 1024,
        "KNOWLEDGE_EMBEDDING_MODEL_PATH": str(resolve_path(env("KNOWLEDGE_EMBEDDING_MODEL_PATH", "models/bge-base-en-v1.5"))),
        "KNOWLEDGE_CHROMA_ENABLED": env_bool("KNOWLEDGE_CHROMA_ENABLED", True),
        "KNOWLEDGE_CHROMA_PATH": str(resolve_path(env("KNOWLEDGE_CHROMA_PATH", "data/knowledge/chroma"))),
        "KNOWLEDGE_CHROMA_COLLECTION": env("KNOWLEDGE_CHROMA_COLLECTION", "course_chunks"),
        "KNOWLEDGE_CHROMA_TOP_K": env_int("KNOWLEDGE_CHROMA_TOP_K", 80, 1, 250),
        "KNOWLEDGE_DENSE_SEARCH_WEIGHT": env_float("KNOWLEDGE_DENSE_SEARCH_WEIGHT", 0.35, 0.0, 0.65),
        "TESTING": False,
        "NOTES_LAB_USER_IDS": env("NOTES_LAB_USER_IDS"),
    }
    app.config.update(apply_overrides(config, overrides))
    if app.config["TESTING"] and not (overrides or {}).get("KNOWLEDGE_CHROMA_ENABLED"):
        app.config["KNOWLEDGE_CHROMA_ENABLED"] = False
    index = ChromaKnowledgeIndex(
        enabled=app.config["KNOWLEDGE_CHROMA_ENABLED"],
        persist_path=app.config["KNOWLEDGE_CHROMA_PATH"],
        collection_name=app.config["KNOWLEDGE_CHROMA_COLLECTION"],
        model_path=app.config["KNOWLEDGE_EMBEDDING_MODEL_PATH"],
        top_k=app.config["KNOWLEDGE_CHROMA_TOP_K"],
    )
    repository = KnowledgeRepository(
        app.config["KNOWLEDGE_DATA_DIR"],
        semantic_index=index,
        dense_weight=app.config["KNOWLEDGE_DENSE_SEARCH_WEIGHT"],
    )
    app.extensions["knowledge_repository"] = repository
    if not app.config["TESTING"]:
        repository.pdf_jobs.resume()
    app.extensions["knowledge_chunk_index"] = index
    app.extensions["notes_encoder"] = ExactBGE(app.config["KNOWLEDGE_EMBEDDING_MODEL_PATH"])

    def authorized(admin: bool) -> bool:
        expected = app.config["KNOWLEDGE_ADMIN_KEY" if admin else "KNOWLEDGE_READ_KEY"]
        header = "X-Knowledge-Admin-Key" if admin else "X-Knowledge-Read-Key"
        supplied = request.headers.get(header, "")
        return bool(expected) and hmac.compare_digest(supplied, expected)

    def deny():
        return jsonify({"ok": False, "error": "Knowledge Service authorization failed."}), 401

    @app.get("/")
    def index():
        status = repository.health()
        return jsonify({
            "ok": True,
            "service": "knowledge",
            "build": BUILD_VERSION,
            "message": "API-only Knowledge Service. Course materials are managed from the Teacher App.",
            "health_url": "/health",
            **status,
        })

    @app.get("/health")
    def health():
        return jsonify({"ok": True, "service": "knowledge", "build": BUILD_VERSION, **repository.health()})

    @app.get("/api/build-info")
    def build_info():
        return jsonify({
            "ok": True,
            "service": "knowledge",
            "build": BUILD_VERSION,
            "storage": "sqlite-metadata+chroma-rrf",
            "retrieval": repository.retrieval_backend_name(),
        })

    @app.get("/api/chapters")
    def chapters():
        if not authorized(False):
            return deny()
        return jsonify({"ok": True, "chapters": repository.chapters()})

    @app.post("/api/notes/lab-evidence")
    def lab_evidence():
        if not app.config["NOTES_LAB_USER_IDS"]:
            return jsonify(ok=False, error="Lab disabled."), 404
        if not authorized(False):
            return deny()
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(ok=False, error="Invalid experiment."), 400
        question, chapter, topic, strategy = (data.get(k) for k in ("question", "chapter_id", "topic", "strategy"))
        weight, depth = data.get("weight", 0.5), data.get("depth", 20)
        if (not all(isinstance(v, str) and v.strip() for v in (question, chapter, topic, strategy))
                or not 3 <= len(question) <= 1000 or len(topic) > 120 or len(chapter) > 512
                or type(weight) not in (float, int) or not 0 < weight < 1
                or type(depth) is not int or not 16 <= depth <= 100):
            return jsonify(ok=False, error="Invalid experiment parameters."), 400
        try:
            client = Experiment(repository, app.extensions["notes_encoder"], strategy, weight, depth)
        except ExperimentError:
            return jsonify(ok=False, error="Unknown strategy."), 400
        trace = {}
        try:
            result = retrieve_answer(client, question, chapter, topic, trace)
        except ExperimentError as exc:
            app.logger.warning("Lab retrieval unavailable: %s", exc)
            return jsonify(ok=False, error="Lab retrieval unavailable."), 503
        return jsonify(ok=True, strategy=strategy, result=result, trace=trace)

    @app.post("/api/notes/evidence")
    def notes_evidence():
        if not authorized(False):
            return deny()
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(ok=False, error="Expected a Notes request."), 400
        question = str(data.get("question") or "").strip()
        chapter = str(data.get("chapter_id") or "").strip()
        topic = " ".join(str(data.get("topic") or question).casefold().split())
        if not chapter or not 3 <= len(question) <= 1000 or not 1 <= len(topic) <= 120:
            return jsonify(ok=False, error="Invalid Notes question, topic or chapter."), 400
        strategy = data.get("strategy", "V9")
        if strategy not in ("V9", "V10", "V11"):
            return jsonify(ok=False, error="Unsupported Notes strategy."), 400
        try:
            result, source = v9_evidence(repository, app.extensions["notes_encoder"],
                                         question, chapter, topic, {}, strategy=strategy)
        except ExperimentError as exc:
            app.logger.warning("%s retrieval unavailable: %s", strategy, exc)
            return jsonify(ok=False, error=f"{strategy} retrieval unavailable."), 503
        return jsonify(ok=True, strategy=strategy, result=result, topic_source=source)

    @app.post("/api/search")
    def search():
        if not authorized(False):
            return deny()
        data = request.get_json(silent=True) or {}
        result = repository.search(
            query=str(data.get("query") or ""),
            limit=data.get("limit") or 8,
            chapter_id=str(data.get("chapter_id") or ""),
            used=data.get("used") if isinstance(data.get("used"), dict) else {},
            topic_mode=data.get("topic_mode") is True,
            neighbor_pages=data.get("neighbor_pages") or 0,
            trace_pool=app.config.get("NOTES_LOCAL_LAB", False),
        )
        return jsonify({"ok": True, **result, "count": len(result["results"])})

    @app.post("/api/matching-candidates")
    def matching_candidates():
        if not authorized(False):
            return deny()
        data = request.get_json(silent=True) or {}
        chapter_id = str(data.get("chapter_id") or "")
        if not chapter_id:
            return jsonify({"ok": False, "error": "chapter_id is required."}), 400
        items = repository.matching_candidates(str(data.get("query") or ""), chapter_id, data.get("limit") or 12)
        return jsonify({"ok": True, "candidates": items, "count": len(items)})

    @app.get("/api/documents/<document_id>/pages")
    def read_pages(document_id):
        if not authorized(False):
            return deny()
        try:
            repository.get_document(document_id)
        except KeyError:
            abort(404)
        return jsonify(ok=True, pages=repository.pages(document_id))

    @app.get("/api/documents/<document_id>/file")
    def read_file(document_id):
        if not authorized(False):
            return deny()
        try:
            doc = repository.get_document(document_id)
        except KeyError:
            abort(404)
        path = (repository.upload_dir / doc["stored_path"]).resolve()
        if not path.is_relative_to(repository.upload_dir.resolve()) or not path.is_file():
            abort(404)
        return send_file(path, download_name=doc["filename"], as_attachment=path.suffix.lower() != ".pdf")

    @app.get("/api/admin/documents")
    def documents():
        if not authorized(True):
            return deny()
        return jsonify({"ok": True, "documents": repository.documents()})

    @app.get("/api/admin/documents/<document_id>/pages")
    def document_pages(document_id: str):
        if not authorized(True):
            return deny()
        try:
            repository.get_document(document_id)
        except KeyError:
            return jsonify({"ok": False, "error": "Document not found."}), 404
        return jsonify({"ok": True, "pages": repository.pages(document_id)})

    @app.get("/api/admin/documents/<document_id>/extraction")
    def extraction_report(document_id):
        if not authorized(True):
            return deny()
        report = repository.pdf_jobs.report(document_id)
        if report is None:
            return jsonify(ok=False, error="No PDF report. Upload the original PDF to process legacy material."), 404
        return jsonify(ok=True, report=report)

    @app.post("/api/admin/documents/<document_id>/extraction/review")
    def review_extraction(document_id):
        if not authorized(True):
            return deny()
        data = request.get_json(silent=True)
        if not isinstance(data,dict):
            return jsonify(ok=False,error="Expected a review action."), 400
        try:
            teacher = str(data.get("teacher") or "admin")[:128]
            result = repository.pdf_jobs.review(document_id,data,teacher)
        except KeyError:
            return jsonify(ok=False,error="No PDF report for this document."), 404
        except ValueError as exc:
            return jsonify(ok=False,error=str(exc)), 409
        except (OSError,IndexError):
            return jsonify(ok=False,error="Cannot read the source PDF."), 422
        return jsonify(ok=True,**result), 200, {"Cache-Control":"no-store"}

    @app.post("/api/admin/documents/<document_id>/extraction/retry")
    def retry_extraction(document_id):
        if not authorized(True):
            return deny()
        try:
            repository.pdf_jobs.schedule(document_id, retry=True)
        except KeyError:
            return jsonify(ok=False, error="No PDF report for this document."), 404
        except ValueError as exc:
            return jsonify(ok=False, error=str(exc)), 409
        return jsonify(ok=True, report=repository.pdf_jobs.report(document_id)), 202

    @app.post("/api/admin/documents")
    def upload_document():
        if not authorized(True):
            return deny()
        uploaded = request.files.get("file")
        if uploaded is None or not uploaded.filename:
            return jsonify({"ok": False, "error": "A course-material file is required."}), 400
        filename = secure_filename(uploaded.filename)
        if Path(filename).suffix.casefold() not in {".pdf", ".docx", ".txt"}:
            return jsonify({"ok": False, "error": "Only PDF, DOCX, and TXT files are supported."}), 400
        try:
            document = repository.upload(uploaded.read(), filename, str(request.form.get("uploaded_by") or ""))
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 422
        except Exception:
            app.logger.exception("Knowledge indexing failed")
            return jsonify({"ok": False, "error": "The material could not be indexed."}), 422
        return jsonify({"ok": True, "document": document}), 201

    @app.delete("/api/admin/documents/<document_id>")
    def delete_document(document_id: str):
        if not authorized(True):
            return deny()
        if not repository.delete(document_id):
            return jsonify({"ok": False, "error": "Document not found."}), 404
        return jsonify({"ok": True})

    @app.errorhandler(413)
    def too_large(_error):
        return jsonify({"ok": False, "error": "The uploaded file exceeds the configured size limit."}), 413

    @app.errorhandler(500)
    def internal_error(_error):
        app.logger.exception("Unhandled Knowledge Service error")
        return jsonify({"ok": False, "error": "The Knowledge Service could not complete the request."}), 500

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(
        host=env("KNOWLEDGE_HOST", "127.0.0.1"),
        port=env_int("KNOWLEDGE_PORT", 5100, 1, 65535),
        debug=False,
    )
