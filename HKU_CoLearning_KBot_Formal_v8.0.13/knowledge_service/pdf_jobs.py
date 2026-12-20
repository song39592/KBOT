"""A persisted, per-document OCR job. Native chunks commit before any network I/O."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from . import pdf_coze, pdf_fallback
from .document_parser import MATH_PREFIX, OCR_PREFIX, parse_document
from .pdf_review import preview_id

_WORKERS = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pdf-ocr")
_LEASE = 900


class _Superseded(Exception):
    pass


class PdfJobs:
    def __init__(self, repo):
        self.repo = repo
        self.cache = Path(os.getenv("KBOT_PDF_CACHE_DIR") or repo.data_dir / "pdf_receipts")

    @staticmethod
    def enabled():
        return pdf_coze.Settings.local_status()["upload_enabled"]

    @staticmethod
    def register(db, doc_id, pages):
        try:
            regions = pdf_fallback.diagnostics(pages)
            state = "queued" if regions else "no_targets"
            if not PdfJobs.enabled():
                state = "disabled"
            info = dict(state=state, batches=[], regions=regions, policy=pdf_fallback.POLICY)
        except Exception as exc:
            info = dict(state="failed", batches=[], regions=[], error=type(exc).__name__)
        db.execute("INSERT OR IGNORE INTO pdf_jobs VALUES(?,?,?,?,?)",
                   (doc_id, uuid4().hex, info["state"], time.time(), json.dumps(info)))

    def report(self, doc_id, *, detail=True):
        with self.repo._connect() as db:
            row = db.execute("""SELECT j.*,d.filename,d.page_count,d.chunk_count FROM pdf_jobs j
                                JOIN documents d ON d.id=j.document_id WHERE j.document_id=?""", (doc_id,)).fetchone()
        if not row:
            return None
        job = json.loads(row["payload"])
        result = pdf_fallback.summary(job)
        result.update(filename=row["filename"], pages=row["page_count"], chunks=row["chunk_count"])
        result["state"] = row["state"]
        result["updated"] = row["updated"]
        if row["state"] == "running" and row["updated"] < time.time()-_LEASE:
            result["state"] = "interrupted"
        if detail:
            result["batches"] = job["batches"]
            result["items"] = [{k:v for k,v in r.items() if k != "anchors"} for r in job["regions"]]
        return result

    @staticmethod
    def _preview(data, r):
        import pdfplumber
        from .pdf_ocr import _render_lock
        with pdfplumber.open(BytesIO(data)) as pdf:
            p = pdf.pages[r["page"]-1]
            cropped = p.crop(tuple(r["crop"]))
            dpi = min(216,72*3200/max(p.width,p.height))
            with _render_lock:
                image = cropped.to_image(resolution=dpi,antialias=True).original
            image.thumbnail((1450,580))
            output = BytesIO()
            image.save(output,format="PNG")
        return base64.b64encode(output.getvalue()).decode("ascii")

    def review(self, doc_id, payload, teacher):
        """Local-only review. Apply once, against the exact report the teacher saw."""
        with self.repo._connect() as db:
            row = db.execute("SELECT * FROM pdf_jobs WHERE document_id=?", (doc_id,)).fetchone()
        if not row:
            raise KeyError(doc_id)
        if row["state"] not in {"complete","partial"} or row["updated"]!=payload.get("updated"):
            raise ValueError("Report changed or processing is active. Refresh first.")
        job = json.loads(row["payload"])
        action = payload.get("action")
        doc = self.repo.get_document(doc_id)
        data = (self.repo.upload_dir/doc["stored_path"]).read_bytes()
        if hashlib.sha256(data).hexdigest()!=doc["sha256"]:
            raise ValueError("The stored PDF has changed.")
        if action=="recheck":
            if not pdf_fallback.summary(job)["legacy_held"]:
                raise ValueError("No earlier holds need a local recheck.")
            pdf_fallback.recheck(data,job,self.cache)
        else:
            index = payload.get("region")
            if type(index) is not int or not 1<=index<=len(job["regions"]):
                raise ValueError("Invalid region number.")
            r = job["regions"][index-1]
            if r["state"]!="held":
                raise ValueError("Only held regions can be reviewed.")
            if action=="preview":
                return dict(png=self._preview(data,r))
            if action=="ignore":
                r.update(state="local_only", detail="teacher_skipped")
            elif action in {"approve","edit"}:
                value = r.get("candidate") if action=="approve" else payload.get("value")
                if not pdf_fallback.reviewable(value,r["kind"]):
                    raise ValueError("Use a complete, safe, single-line transcription.")
                r.update(state="validated",value=value,check="manual")
            else:
                raise ValueError("Unknown review action.")
            r.update(review=dict(action=action,by=teacher,at=time.time()),policy=pdf_fallback.POLICY)

        # Both callbacks run in the same BEGIN IMMEDIATE transaction. Reject stale edits
        # before changing any page, including after deletion and re-import of a document.
        def checkpoint(db, final=True):
            if not db.execute("""UPDATE pdf_jobs SET state=?,payload=?,updated=?
                               WHERE document_id=? AND run_id=? AND updated=?""",
                              (job["state"],json.dumps(job,ensure_ascii=False),
                               time.time() if final else row["updated"],
                               doc_id,row["run_id"],row["updated"])).rowcount:
                raise ValueError("Report changed. Refresh first.")

        self._commit(doc,job,checkpoint)
        return dict(report=self.report(doc_id))

    def schedule(self, doc_id, *, retry=False):
        """Only an explicit teacher action may repeat a known failed request."""
        with self.repo._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM pdf_jobs WHERE document_id=?", (doc_id,)).fetchone()
            if not row:
                raise KeyError(doc_id)
            state = row["state"]
            stale = state == "running" and row["updated"] < time.time()-_LEASE
            if retry:
                if not (state in {"failed", "partial", "disabled"} or stale):
                    raise ValueError("There are no failed requests to retry.")
                if not self.enabled():
                    raise ValueError("Enable the PDF bot on the Knowledge Service first.")
                job = json.loads(row["payload"])
                for r in job["regions"]:
                    if r["state"] == "retry":
                        r.update(state="queued")
                        r.pop("detail", None)
                job.update(state="queued", manual_retry=True)
                job.pop("error", None)
                db.execute("UPDATE pdf_jobs SET state='queued',run_id=?,payload=?,updated=? WHERE document_id=?",
                           (uuid4().hex, json.dumps(job), time.time(), doc_id))
            elif state != "queued":
                return
        _WORKERS.submit(self._run, doc_id)

    def resume(self):
        # No automatic retry after an uncertain remote outcome.
        with self.repo._connect() as db:
            ids = db.execute("SELECT document_id FROM pdf_jobs WHERE state='queued'").fetchall()
        if ids and self.enabled():
            for row in ids:
                self.schedule(row[0])

    def attach(self, doc, pages=None):
        if not doc["filename"].lower().endswith(".pdf"):
            return doc
        doc_id = doc["id"]
        report = self.report(doc_id, detail=False)
        if pages is None and (not report or report["state"] == "disabled") and self.enabled():
            # First upload after a local-only import. Rebuild diagnostics, retain all local IDs.
            data = (self.repo.upload_dir / doc["stored_path"]).read_bytes()
            if hashlib.sha256(data).hexdigest() != doc["sha256"]:
                raise ValueError("The stored PDF has changed.")
            parsed = parse_document(data, doc["filename"])
            with self.repo._connect() as db:
                db.execute("DELETE FROM pdf_jobs WHERE document_id=? AND state='disabled'", (doc_id,))
                self.register(db, doc_id, parsed)
            report = self.report(doc_id, detail=False)
        if report:
            doc["extraction"] = report
            if report["state"] == "queued":
                self.schedule(doc_id)
        return doc

    def _run(self, doc_id):
        with self.repo._connect() as db:
            changed = db.execute("UPDATE pdf_jobs SET state='running',updated=? WHERE document_id=? AND state='queued'",
                                 (time.time(),doc_id)).rowcount
            if not changed:
                return
            row = db.execute("SELECT * FROM pdf_jobs WHERE document_id=?", (doc_id,)).fetchone()
        run_id = row["run_id"]
        job = json.loads(row["payload"])
        job["state"] = "running"

        def checkpoint(db=None, final=True):
            if db is None:
                with self.repo._connect() as connection:
                    return checkpoint(connection)
            if not db.execute("UPDATE pdf_jobs SET payload=?,state=?,updated=? WHERE document_id=? AND run_id=?",
                              (json.dumps(job,ensure_ascii=False),job["state"],time.time(),doc_id,run_id)).rowcount:
                raise _Superseded()

        def send(batch):
            return pdf_coze.submit([batch], confirm=preview_id([batch]), cache=self.cache,
                                   retry_failed=job.get("manual_retry",False))[0]

        try:
            checkpoint()
            doc = self.repo.get_document(doc_id)
            data = (self.repo.upload_dir/doc["stored_path"]).read_bytes()
            if hashlib.sha256(data).hexdigest() != doc["sha256"]:
                raise ValueError("PDF digest mismatch")
            if not job["regions"]:
                job["regions"] = pdf_fallback.diagnostics(parse_document(data, doc["filename"]))
            if job["regions"]:
                try:
                    pdf_coze.Settings.configured()
                except pdf_coze.ReviewError as exc:
                    # Configuration errors name missing settings without including their values.
                    job["error"] = str(exc)
                    raise
                pdf_fallback.enrich(data, job, send, checkpoint)
            # Rollback must never leave uncommitted chunk IDs in the failure report.
            before_commit = deepcopy(job)
            try:
                self._commit(doc,job,checkpoint)
            except Exception:
                job = before_commit
                raise
        except _Superseded:
            return
        except Exception as exc:
            job.update(state="failed",error=job.get("error") or type(exc).__name__)
            for r in job["regions"]:
                if r["state"] in {"queued","validated"}:
                    r.update(state="retry",detail=job["error"])
            try:
                checkpoint()
            except _Superseded:
                pass

    def _commit(self, doc, job, checkpoint):
        """Append separate evidence. Never renumber original chunks, facts or citations."""
        repo = self.repo
        doc_id = doc["id"]
        additions = []
        indexed = []
        with repo._lock, repo._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            checkpoint(db, final=False)
            pages = {row["page"]:row for row in db.execute("SELECT * FROM pages WHERE document_id=?", (doc_id,))}
            position = db.execute("SELECT count(*) FROM chunks WHERE document_id=?", (doc_id,)).fetchone()[0]
            known = {(p, line.strip()) for p,row in pages.items() for line in row["text"].splitlines()}
            for r in job["regions"]:
                if r["state"] != "validated":
                    continue
                p = r["page"]
                row = pages.get(p)
                if row is None:
                    r.update(state="held",detail="missing_page")
                    continue
                text = (MATH_PREFIX if r["kind"]=="formula" else OCR_PREFIX) + r["value"]
                if (p,text) in known or (p,r["value"]) in known:
                    r["state"] = "existing"
                    continue
                known.add((p,text))
                chapter = row["chapter_label"]
                section = row["section_label"]
                chapter_id = f"{doc_id}:{repo._slug(chapter)}"
                section_id = f"{chapter_id}:{repo._slug(section)}"
                cid = f"{doc_id}:{position:05d}"
                key = "K-"+hashlib.sha256(f"{doc_id}:{p}:{text}".encode()).hexdigest()[:24]
                db.execute("INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (cid,doc_id,chapter_id,chapter,section_id,section,p,position,text,key))
                db.execute("UPDATE pages SET text=text||? WHERE document_id=? AND page=?", ("\n"+text,doc_id,p))
                indexed.append(dict(id=cid, document_id=doc_id,source_file=doc["filename"],document_label=doc["label"],
                                    chapter_id=chapter_id,chapter_label=chapter,section_id=section_id,section_label=section,
                                    page=p,position=position,text=text,knowledge_key=key))
                additions.append((r,cid))
                position += 1
            db.execute("UPDATE documents SET chunk_count=? WHERE id=?", (position,doc_id))
            for r,cid in additions:
                r.update(state="added",chunk_id=cid)
            job["state"] = "complete" if job["regions"] else "no_targets"
            if any(r["state"]=="retry" for r in job["regions"]):
                job["state"] = "partial"
            checkpoint(db)
        repo._sync_semantic_index(indexed)
