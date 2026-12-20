"""Local diagnostics and optional, account-restricted server experiments."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, abort, current_app, g, jsonify, request, session
from sqlalchemy import BigInteger, Column, Index, Integer, MetaData, String, Table, Text, text
from sqlalchemy.dialects.mysql import LONGTEXT

from common.auth import student_login_required
from common.coze_transport import AgentConfig, AgentKind, CozeAgentRouter
from common.knowledge_client import KnowledgeServiceError
from common.models import User, db
from common.notes_engine import references_from_chunks
from student_app.blueprints.notes import run_retrieval
from student_app.notes_budget import BUDGETS
from student_app.notes_experiment import (
    EVIDENCE_TRIAL, JOINT_TRIAL, PAGE_TRIAL, REVIEW_TRIAL, ROUTE_TRIAL, STRATEGIES,
    Experiment, ExperimentError, ExactBGE,
)

bp = Blueprint("notes_lab", __name__, url_prefix="/api/notes/lab")

# Separate metadata keeps the optional table out of normal student/teacher startup.
server_runs = Table(
    "notes_lab", MetaData(),
    Column("seq", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True),
    Column("id", String(64), unique=True, nullable=False),
    Column("owner", String(80), nullable=False),
    Column("case_key", String(64), nullable=False),
    Column("payload", Text().with_variant(LONGTEXT, "mysql"), nullable=False),
    Column("expected", Text().with_variant(LONGTEXT, "mysql")),
    Index("lab_owner_seq", "owner", "seq"), Index("lab_case", "owner", "case_key", "seq"),
    mysql_engine="InnoDB", mysql_charset="utf8mb4",
)


def install_server(app):
    ids = frozenset(int(x) for part in app.config["NOTES_LAB_USER_IDS"].split(",")
                    if (x := part.strip()).isascii() and x.isdecimal() and len(x) <= 10 and int(x) > 0)
    if not ids or app.secret_key == "local-development-secret-change-before-deployment" or not app.secret_key:
        app.logger.warning("Notes lab disabled: check authorized IDs and student session secret.")
        return
    install(app, server_ids=ids)


def permitted():
    ids = current_app.extensions.get("lab_server_ids")
    if ids is None:
        return "notes_lab" in current_app.extensions
    uid = session.get("student_user_id")
    if uid not in ids:
        return False
    if not hasattr(g, "lab_allowed"):
        user = db.session.get(User, uid)
        g.lab_allowed = bool(user and user.username == session.get("student_username")
                             and user.role.casefold() in ("student", "learner"))
    return g.lab_allowed


@bp.before_request
def restrict_lab():
    if "lab_server_ids" in current_app.extensions and not permitted():
        abort(403 if session.get("student_username") else 401)


def owner():
    if "lab_server_ids" in current_app.extensions:
        return f"uid:{session['student_user_id']}"
    return session["student_username"]


def install(app, repo=None, model_path=None, *, server_ids=None):
    if server_ids:
        app.extensions["lab_server_ids"] = server_ids
    if repo is not None:
        app.extensions.update(lab_repo=repo, lab_encoder=ExactBGE(model_path))
    root = Path(__file__).resolve().parents[1]
    files = ["knowledge_service/" + name + ".py" for name in ("repository", "retrieval", "app")]
    files += ["common/notes_engine.py", "common/notes_evidence.py", "common/notes_topic.py", "student_app/blueprints/notes.py", "common/knowledge_client.py"]
    files.extend(["student_app/notes_experiment.py", "student_app/notes_rerank.py", "student_app/notes_budget.py",
                  "student_app/notes_lab.py", "student_app/notes_pairs.py", "student_app/notes_routes.py",
                  "student_app/notes_pages.py", "student_app/notes_grounding.py", "student_app/notes_v11.py",
                  "student_app/notes_retrieval.py", "common/embedding_utils.py"])
    app.config["NOTES_LAB_BUILD"] = hashlib.sha256(b"".join(
        (root / name).read_bytes() for name in files)).hexdigest()[:10]
    with app.app_context():
        if server_ids and db.engine.dialect.name in ("mysql", "sqlite"):
            server_runs.create(db.engine, checkfirst=True)
            app.extensions["lab_order"] = "seq"
        elif db.engine.dialect.name == "sqlite":
            db.session.execute(text("""CREATE TABLE IF NOT EXISTS notes_lab (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, case_key TEXT NOT NULL,
                payload TEXT NOT NULL, expected TEXT)"""))
            app.extensions["lab_order"] = "rowid"
        else:
            raise RuntimeError("Notes lab requires SQLite or server MySQL")
        db.session.commit()
    app.extensions["notes_lab"] = save
    app.register_blueprint(bp)


def save(record_id, chapter, topic, question, label, result, trace, replay=False, sample=None):
    search = trace["search"]
    chunks = search["results"]
    used = {c["reference_id"] for c in result["citations"]}
    candidates = []
    for ref, chunk in zip(references_from_chunks(chunks), chunks):
        candidates.append(dict(ref, cited=ref["reference_id"] in used,
                               selection=chunk.get("selection_score"),
                               question_rank=chunk.get("question_rank"),
                               topic_match=bool(chunk.get("topic_terms")),
                               topic_rank_score=chunk.get("topic_rank_score"),
                               lexical=chunk.get("lexical_relevance"),
                               semantic=chunk.get("semantic_relevance"),
                               **{k: chunk.get(k) for k in ("bm25", "sparse_rank", "dense_rank", "rrf_relevance", "fusion_rank")}))
    key = hashlib.sha256(json.dumps([chapter, topic, question]).encode()).hexdigest()
    data = dict(id=record_id, case=key, chapter=chapter, topic=topic, question=question,
                label=str(label or "").strip()[:48] or "Baseline", build=current_app.config["NOTES_LAB_BUILD"],
                time=datetime.now(timezone.utc).isoformat(timespec="seconds"), replay=replay,
                backend=search.get("retrieval_backend"), fusion=search.get("retrieval_fusion"),
                retrieval_ms=trace["retrieval_ms"], answer_ms=trace["answer_ms"],
                experiment=trace.get("experiment"), topic_audit=search.get("topic_audit"), pool=search.get("pool", []), candidates=candidates, answer=result["answer"],
                source=result["answering_source"], status=result.get("evidence_status"),
                decisions=trace.get("decisions", []), routes=trace.get("routes"),
                method=trace.get("method", result["answering_source"]), sentences=trace.get("sentences", []))
    if sample:
        data.update(sample=sample)
    params = dict(id=record_id, owner=owner(), key=key, data=json.dumps(data))
    if sample and "expected_pages" in sample:
        gold = json.dumps(sample["expected_pages"])
    else:
        order = current_app.extensions["lab_order"]
        gold = db.session.execute(text(f"""SELECT expected FROM notes_lab
            WHERE owner=:owner AND case_key=:key ORDER BY {order} DESC LIMIT 1"""), params).scalar()
    db.session.execute(text("""INSERT INTO notes_lab (id,owner,case_key,payload,expected)
        VALUES (:id,:owner,:key,:data,:gold)"""), dict(params, gold=gold))


def evaluate(row, expected):
    pages = [c["page"] for c in row["candidates"]]
    cited = list(dict.fromkeys(c["page"] for c in row["candidates"] if c["cited"]))
    row.update(pages=pages, cited=cited, expected=expected, diagnosis="Unlabelled",
               recall=None, precision=None, citation_recall=None, reciprocal_rank=None)
    if expected is None:
        return row
    gold = set(expected)
    if not gold:
        row["diagnosis"] = "Unexpected citation" if cited else "No citation expected"
        return row
    retrieved = gold.intersection(pages)
    hits = gold.intersection(cited)
    row.update(recall=len(retrieved)/len(gold), citation_recall=len(hits)/len(gold),
               precision=len(hits)/len(cited) if cited else 0,
               reciprocal_rank=next((1/i for i, p in enumerate(pages, 1) if p in gold), 0))
    if gold - retrieved:
        k = (row.get("experiment") or {}).get("requested_k", len(pages) if row.get("routes") else 8)
        row["diagnosis"] = (f"Dropped before top {k}" if gold <= {p["page"] for p in row["pool"]}
                            else "Missing from pool")
    elif gold - hits:
        row["diagnosis"] = "Missed at citation"
    elif set(cited) - gold:
        row["diagnosis"] = "Extra citations"
    else:
        row["diagnosis"] = "Exact pages"
    return row


def rows(record_id=None):
    sql = "SELECT payload,expected FROM notes_lab WHERE owner=:owner"
    if record_id:
        sql += " AND id=:id"
    records = db.session.execute(text(sql + " ORDER BY " + current_app.extensions["lab_order"] + " DESC"),
                                 dict(owner=owner(), id=record_id))
    for payload, expected in records:
        yield evaluate(json.loads(payload), json.loads(expected) if expected else None)


def get_row(record_id):
    return next(rows(record_id), None) or abort(404)


@bp.get("")
@student_login_required
def history():
    return jsonify(ok=True, rows=[{k: v for k, v in r.items() if k not in
                   ("pool", "decisions", "sentences", "candidates", "answer", "routes")} for r in rows()])


@bp.get("/<record_id>")
@student_login_required
def detail(record_id):
    return jsonify(ok=True, row=get_row(record_id))


@bp.post("/<record_id>/expected")
@student_login_required
def set_expected(record_id):
    row = get_row(record_id)
    body = request.get_json()
    if not isinstance(body, dict) or "pages" not in body:
        abort(400)
    pages = body["pages"]
    if pages is not None:
        if not isinstance(pages, list) or any(type(p) is not int or not 0 < p <= 100000 for p in pages):
            return jsonify(ok=False, error="Enter positive page numbers."), 400
        pages = json.dumps(sorted(set(pages)))
    db.session.execute(text("UPDATE notes_lab SET expected=:pages WHERE owner=:owner AND case_key=:key"),
                       dict(owner=owner(), key=row["case"], pages=pages))
    db.session.commit()
    return jsonify(ok=True)


def experiment(strategy, weight, depth):
    if "lab_server_ids" in current_app.extensions:
        return dict(strategy=strategy, weight=weight, depth=depth)
    if strategy == "V4" and "lab_repo" not in current_app.extensions:
        return None  # original HTTP client for older lab integrations
    if "lab_repo" not in current_app.extensions:
        raise ExperimentError("Start the Windows Notes lab to use retrieval experiments.")
    return Experiment(current_app.extensions["lab_repo"], current_app.extensions["lab_encoder"],
                      strategy, weight, depth)


def execute(client, question, chapter, topic, offline, trace):
    if isinstance(client, dict):
        from student_app.services import knowledge_client
        return knowledge_client().lab_evidence(question, chapter, topic, trace, **client)
    return run_retrieval(question, chapter, topic, offline, trace, client=client)


@bp.post("/<record_id>/replay")
@student_login_required
def replay(record_id):
    row = get_row(record_id)
    label = str(request.get_json().get("label") or "").strip()
    if not label or len(label) > 48 or label == row["label"]:
        return jsonify(ok=False, error="Choose a different experiment label."), 400
    trace = {}
    offline = CozeAgentRouter({AgentKind.NOTES: AgentConfig(AgentKind.NOTES, "", "", "")})
    try:
        config = row.get("experiment") or {}
        client = experiment(config.get("strategy", "V4"), config.get("weight") or 0.5, config.get("depth") or 20)
        result = execute(client, row["question"], row["chapter"], row["topic"], offline, trace)
    except ExperimentError as exc:
        return jsonify(ok=False, error=str(exc)), 503
    except KnowledgeServiceError:
        return jsonify(ok=False, error="Knowledge service unavailable."), 503
    record_id = uuid4().hex
    save(record_id, row["chapter"], row["topic"], row["question"], label, result, trace, True, dict(row["sample"], expected_pages=row["expected"]) if row.get("sample") else None)
    db.session.commit()
    return jsonify(ok=True, id=record_id)


@bp.get("/export.xlsx")
@student_login_required
def export():
    from flask import send_file
    from student_app.notes_lab_export import workbook
    selected = request.args.getlist("group")
    runs = [r for r in rows() if not selected or r["label"] + " · " + r["build"] in selected]
    if not runs:
        abort(404)
    return send_file(workbook(runs), as_attachment=True, download_name="Notes-retrieval.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

@bp.post("/import")
@student_login_required
def run_dataset():
    from werkzeug.utils import secure_filename
    from student_app.services import knowledge_client

    def error(msg):
        return jsonify(ok=False, error=msg), 400

    if request.content_length and request.content_length > 2500000:
        return error("Dataset too large.")
    body = request.get_json()
    if not isinstance(body, dict) or not isinstance(body.get("dataset"), dict):
        return error("Expected a dataset object.")
    dataset = body["dataset"]
    label = str(body.get("label") or "").strip()
    cases = dataset.get("cases")
    source = dataset.get("source_file")
    if not 1 <= len(label) <= 48 or not isinstance(source, str) or not source.strip():
        return error("Provide a label and source_file.")
    if not isinstance(cases, list) or not 1 <= len(cases) <= 150:
        return error("Provide 1–150 cases.")
    build = current_app.config["NOTES_LAB_BUILD"]
    mode = body.get("strategy", "V4")
    comparisons = {"all": STRATEGIES, "evidence": EVIDENCE_TRIAL, "budgets": tuple(BUDGETS),
                   "routes": ROUTE_TRIAL, "pages": PAGE_TRIAL, "joint": JOINT_TRIAL, "review": REVIEW_TRIAL}
    if mode not in (*STRATEGIES, *EVIDENCE_TRIAL, *BUDGETS, *ROUTE_TRIAL, *PAGE_TRIAL, *REVIEW_TRIAL, *comparisons):
        return error("Unknown retrieval strategy.")
    modes = comparisons.get(mode, (mode,))
    weight, depth = body.get("weight", 0.5), body.get("depth", 20)
    if type(weight) not in (int, float) or not 0 < weight < 1 or type(depth) is not int or not 16 <= depth <= 100:
        return error("Use a weight between 0 and 1 (exclusive) and depth 16–100.")
    labels = {m: label if mode == "V4" else f"{label} / {m}" for m in modes}
    if max(map(len, labels.values())) > 48:
        return error("Use a shorter experiment label (up to 41 characters).")
    if any(r["label"] in labels.values() and r["build"] == build for r in rows()):
        return error("This experiment already exists. Use a fresh label.")
    try:
        matches = [c for c in knowledge_client().chapters()
                   if c["source_file"].casefold() in {source.casefold(), secure_filename(source).casefold()}]
    except KnowledgeServiceError:
        return error("Could not load chapters.")
    if len(matches) != 1:
        return error("Expected one uploaded chapter matching " + source)
    chapter = matches[0]
    ids, keys = set(), set()
    for i, c in enumerate(cases, 1):
        limits = dict(id=64, category=100, question=1000, topic=120, expected_answer=5000)
        if not isinstance(c, dict) or any(not isinstance(c.get(k), str) or
                not 1 <= len(c[k].strip()) <= limit for k, limit in limits.items()):
            return error(f"Case {i}: check id, category, question, topic and expected_answer.")
        c["topic"] = " ".join(c["topic"].casefold().split())
        c["question"] = c["question"].strip()
        key = (c["topic"], c["question"])
        if c["id"] in ids or key in keys or len(c["question"]) < 3:
            return error(f"Case {i}: duplicate ID, repeated case or short question.")
        ids.add(c["id"])
        keys.add(key)
        pages = c.get("expected_pages")
        if not isinstance(pages, list) or any(type(p) is not int or not
                chapter["first_page"] <= p <= chapter["last_page"] for p in pages):
            return error(f"Case {i}: expected_pages must be a list of valid page numbers.")
    offline = CozeAgentRouter({AgentKind.NOTES: AgentConfig(AgentKind.NOTES, "", "", "")})
    totals, pending = {}, []
    # Release the login and history read transaction before long-running HTTP calls.
    db.session.remove()
    try:
        for m in modes:
            client = experiment(m, weight, depth)
            totals[m] = 0
            for c in cases:
                trace = {}
                result = execute(client, c["question"], chapter["id"], c["topic"], offline, trace)
                totals[m] += set(c["expected_pages"]) == {ref["page"] for ref in result["citations"]}
                sample = {k: c[k] for k in ("id", "category", "expected_answer", "expected_pages")}
                pending.append((labels[m], c, result, trace, sample))
        # Do not hold the SQLite writer lock during embedding and scoring.
        for name, c, result, trace, sample in reversed(pending):
            save(uuid4().hex, chapter["id"], c["topic"], c["question"], name, result, trace, sample=sample)
        db.session.commit()
    except (ExperimentError, KnowledgeServiceError) as exc:
        db.session.rollback()
        return error(f"{m} failed. No runs saved. {exc}")
    groups = [labels[m] + " · " + build for m in modes]
    return jsonify(ok=True, count=len(cases)*len(modes), cases=len(cases), totals=totals,
                   exact=sum(totals.values()), file=chapter["source_file"], group=groups[0], groups=groups)
