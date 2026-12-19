"""Synthetic examples and independent API checks for page-grounded Notes."""
import hashlib
import json
from threading import RLock

from knowledge_service.document_parser import parse_document, split_chunks
from student_app.notes_grounding import choose_pages
from tests.test_notes_v8 import Encoder, URL, details, lab, payload
from tests.test_notes_student_v9 import ASK, services
from tests.test_pdf_layout import _pdf


def row(key, page, text, doc="first"):
    return dict(id=str(key), position=key, page=page, document_id=doc, text=text)


def test_link_equations_to_numbered_examples():
    rows = [row(0, 8, "Example 3.7. Measurements"), row(1, 8, r"[MATH] \frac{7}{8}"),
            row(2, 17, "Example 3.8. Measurements"), row(3, 17, r"[MATH] \frac{4}{11}"),
            row(4, 18, "See Example 3.8 in the notes."), row(5, 18, r"[MATH] \frac{8}{15}")]
    q = "Compare Examples 3.7 and 3.8. What are the fractions?"
    _, chosen = choose_pages(
        None, rows, q, "", [18], [], False, {})
    assert {s.page for s in chosen} == {8, 17}
    assert {s.text for s in chosen if s.text.startswith("\\")} == {r"\frac{7}{8}", r"\frac{4}{11}"}
    assert all(s.text in rows[int(s.key)]["text"] for s in chosen)
    assert not choose_pages(None, rows+[row(6, 8, "Example 3.7", "second")], q, "", [], [], False, {})
    # Same number with two plausible answers is ambiguous.
    assert not choose_pages(None, rows+[row(6, 19, "Example 3.7"), row(7, 19, "[MATH] 3/4")],
                            q, "", [], [], False, {})


def test_nonanswering_page_and_unknown_do_not_create_an_answer():
    rows = [row(0, 23, "Stored experimental results."), row(1, 23, "[MATH] a = 3")]
    assert not choose_pages(None, rows, "Where are the other results?", "extra", [], [], False, {})
    assert not choose_pages(None, rows, "Explain PDF.", "physical density function", [], [], False, {})


def test_hidden_header_keeps_body_and_visible_replacement(monkeypatch):
    monkeypatch.setenv("KBOT_PDF_TITLE_LAYERS", "on")
    commands = """
       BT /F 18 Tf 52 515 Td (Old and very long obsolete chapter heading) Tj ET
       0.2 0.3 0.8 rg 40 500 510 45 re f
       1 1 1 rg BT /F 18 Tf 52 515 Td (Example 7.9) Tj ET
       0 0 0 rg BT /F 12 Tf 52 320 Td (Relevant visible body text.) Tj ET
    """
    text = parse_document(_pdf(commands), "layers.pdf")[0].text
    assert "Example 7.9" in text and "Relevant visible" in text and "obsolete" not in text
    # A frame without an opaque fill cannot cover the original title.
    still = parse_document(_pdf(commands.replace("45 re f", "45 re S")), "frame.pdf")[0].text
    assert "obsolete" in still


def test_only_reviewed_exact_document_is_augmented(tmp_path, monkeypatch):
    monkeypatch.setenv("KBOT_PDF_REVIEWED_DIR", str(tmp_path))
    doc = _pdf("BT /F 14 Tf 50 350 Td (Example 9.8. Findings.) Tj ET")
    digest = hashlib.sha256(doc).hexdigest()
    record = dict(status="ok", approved=True, page=1, value=r"\frac{3}{11}")
    bundle = dict(format="reviewed-math-v1", pdf_sha256=digest,
                  items=[record, record, dict(record, approved=False, value="bad"),
                         dict(record, status="uncertain", value="unknown")])
    path = tmp_path / (digest+".json")
    path.write_text(json.dumps(bundle))
    pages = parse_document(doc, "test.pdf")
    assert [c["text"] for c in split_chunks(pages) if c["text"].startswith("[MATH]")] == [r"[MATH] \frac{3}{11}"]
    assert "Example 9.8" in pages[0].text
    for override in (dict(pdf_sha256="wrong"),dict(items=[dict(record,page=0)]),
                     dict(items=[dict(record,value="one\nsecond")])):
        path.write_text(json.dumps({**bundle, **override}))
        assert "[MATH]" not in parse_document(doc,"test.pdf")[0].text


def test_pdf_fallback_evidence_is_cited_by_v10(services, monkeypatch, tmp_path):
    """Exercise both HTTP interfaces and actual crop, validation, storage and citation code."""
    from dataclasses import replace
    from io import BytesIO
    from tests.test_pdf_fallback import pages, sample_pdf
    knowledge, student, client, _ = services
    student.config["NOTES_STRATEGY"] = "V10"
    repo = knowledge.extensions["knowledge_repository"]
    repo.pdf_jobs.cache = tmp_path / "local-receipts"
    for key, value in dict(COZE_ENABLED="true", KBOT_PDF_COZE="on", COZE_PDF_BOT_ID="12345",
                           COZE_PDF_TOKEN="offline-test", COZE_PDF_API_BASE="https://api.coze.com").items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr("knowledge_service.pdf_jobs._WORKERS.submit", lambda fn,*args: fn(*args))
    diagnostics = [replace(p, text=f"Example 4.{p.page}. Compute the final fraction.") for p in pages(2)]
    monkeypatch.setattr("knowledge_service.repository.parse_document", lambda *args: diagnostics)
    fractions = {1:"3/5", 2:"2/7"}
    def reply(session, cfg, batch, receipt):
        receipt["stage"] = "complete"
        return [dict(id=item["id"], status="ok", value=fractions[target.page])
                for item,target in zip(batch.instruction()["items"],batch.targets,strict=True)]
    monkeypatch.setattr("knowledge_service.pdf_coze._call",reply)
    api = knowledge.test_client()
    auth = {"X-Knowledge-Admin-Key":knowledge.config["KNOWLEDGE_ADMIN_KEY"]}
    upload = api.post("/api/admin/documents",headers=auth,
                      data={"file":(BytesIO(sample_pdf(("=3/5","=2/7"))),"fractions.pdf")})
    assert upload.status_code==201
    doc = upload.json["document"]["id"]
    report = api.get(f"/api/admin/documents/{doc}/extraction",headers=auth).json["report"]
    assert report["rechecked"]==report["added"]==2
    chapter = next(c["id"] for c in repo.chapters() if c["document_id"]==doc)
    answer = client.post(ASK,json=dict(question="Compare Examples 4.1 and 4.2. What are the fractions?",
                                      topic="general",chapter_id=chapter)).json
    assert answer["retrieval_strategy"]=="V10"
    cited = {ref["chunk_id"]:ref for ref in answer["citations"]}
    for item in report["items"]:
        source = cited[item["chunk_id"]]
        assert source["page"]==item["page"] and fractions[item["page"]] in source["excerpt"]


def test_joint_mode_and_export(lab):
    app, client = lab
    assert b'option value="joint"' in client.get("/notes").data
    data = payload("Compare Examples 1.1 and 1.2.", "joint")
    response = client.post(URL+"/import", json=data)
    assert set(response.json["totals"]) == {"V9", "V10"}
    for r in details(client):
        assert sorted(r["cited"]) == [1, 2] and "Hidden answer" not in r["answer"]
    assert client.get(URL+"/export.xlsx").status_code == 200


def test_default_student_strategy_and_v9_override(monkeypatch):
    from student_app.app import create_app
    config = dict(TESTING=True, SECRET_KEY="isolated-test", COZE_ENABLED=False,
                  SQLALCHEMY_DATABASE_URI="sqlite:///:memory:")
    monkeypatch.delenv("KBOT_NOTES_STRATEGY", raising=False)
    assert create_app(config).config["NOTES_STRATEGY"] == "V10"
    monkeypatch.setenv("KBOT_NOTES_STRATEGY", "V9")
    assert create_app(config).config["NOTES_STRATEGY"] == "V9"


def test_student_v10_explicit_and_missing_model_fallback(services, tmp_path):
    knowledge, app, client, request = services
    app.config["NOTES_STRATEGY"]="V10"
    answer = client.post(ASK, json=request).json
    assert answer["retrieval_strategy"]=="V10" and sorted(r["page"] for r in answer["citations"])==[1,2]
    stub = Encoder()
    stub.path = str(tmp_path / "bge")
    stub.lock = RLock()
    knowledge.extensions["notes_encoder"]=stub
    data = client.post(ASK, json={**request, "question":"What does entropy measure?"}).json
    assert data["retrieval_strategy"]=="V9" and data["ok"]



def test_match_ordinal_inside_example_and_ignore_other_examples():
    from student_app.notes_grounding import check_specifics
    rows = [row(0, 8, "Example 7.6\nOutput of element 1 = 32"),
            row(1, 9, "Example 7.6\nOutput of element 2 = 5 + 2 = 7 Input: X Output of element 3 = 8"),
            row(2, 10, "Example 7.7\nOutput of element 2 = 8")]
    q = "In Example 7.6, how did we calculate the second output?"
    reason, selected = check_specifics(rows, q, [8], {})
    assert selected[0].page == 9
    assert selected[0].text == "Output of element 2 = 5 + 2 = 7"
    assert not check_specifics(rows, q.replace("second","fourth"), [8], {})
    assert not check_specifics(rows, q.replace("7.6","7.7"), [8], {})


def test_unsupported_named_request_drops_unrelated_citation():
    from student_app.notes_grounding import check_specifics
    r = row(1, 2, "Only generic material on optimization.")
    q = "What exact tolerance is used by SampleOptimizer?"
    assert check_specifics([r], q, [2], {})[1] == []
    assert not check_specifics([r,row(2,3,"SampleOptimizer uses a tolerance of 0.01.")], q, [2], {})
    assert not check_specifics([r], q, [], {})


def test_two_percentages_support_the_requested_breakdown():
    from student_app.notes_grounding import check_specifics
    rows = [row(0,5,"Budget details on marketing."),
            row(1,8,"Allocation for staffing and equipment: 70% and 30%.")]
    q = "How is the budget allocated for staffing and equipment?"
    audit = dict(reason="Weak secondary citation", before_review=[5,8])
    assert check_specifics(rows, q, [5], audit)[1][0].page == 8
    assert not check_specifics(rows, q, [5], dict(reason="Another reason"))
    assert not check_specifics(rows, q, [5], dict(audit,before_review=[5]))
