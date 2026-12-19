"""Explicit, bounded Coze V3 review of preselected PDF crops. Never edits native facts."""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
import re
import time
from uuid import uuid4

from .pdf_numeric import _canonical
from .pdf_review import Batch, MAX_BYTES, MAX_PIXELS, MAX_TARGETS, preview_id

PDF_ENV = Path(__file__).resolve().parents[1] / ".env.pdf"


class ReviewError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    base: str
    bot: str
    token: str = field(repr=False)
    revision: str = "v2.3-1"

    @staticmethod
    def _local_values():
        """Resolve the PDF-only profile without exporting its values to other services."""
        from common.config import coze_runtime_enabled, env

        local = {}
        if PDF_ENV.is_file():
            from dotenv import dotenv_values
            local = dotenv_values(PDF_ENV, encoding="utf-8-sig", interpolate=False)

        def setting(name):
            return env(name, local.get(name) or "")

        base = setting("COZE_PDF_API_BASE") or env("COZE_API_BASE") or "https://api.coze.com"
        return (coze_runtime_enabled() and setting("KBOT_PDF_COZE").lower() == "on",
                base.rstrip("/"), setting("COZE_PDF_BOT_ID"), setting("COZE_PDF_TOKEN"),
                setting("COZE_PDF_REVISION") or "v2.3-1")

    @classmethod
    def local_status(cls):
        """Offline diagnostics. Never print a token, including a partially entered one."""
        enabled, base, bot, token, revision = cls._local_values()
        return {"api_base": base if base in {"https://api.coze.com", "https://api.coze.cn"} else "invalid",
                "bot_id": bot if re.fullmatch(r"[0-9]{1,32}", bot) else "missing or invalid",
                "revision": revision, "upload_enabled": enabled,
                "token_present": bool(token), "network_check": "not performed"}

    @classmethod
    def configured(cls):
        enabled, base, bot, token, revision = cls._local_values()
        if not enabled:
            raise ReviewError("PDF upload disabled. Check COZE_ENABLED and KBOT_PDF_COZE.")
        return cls(base, bot, token, revision)

    def __post_init__(self):
        if self.base not in {"https://api.coze.com", "https://api.coze.cn"}:
            raise ReviewError("Expected an official Coze API host")
        if not re.fullmatch(r"[0-9]{1,32}", self.bot) or not self.token or re.search(r"\s", self.token):
            raise ReviewError("Configure dedicated COZE_PDF_BOT_ID and COZE_PDF_TOKEN")


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate key")
    return obj


def _valid(value, kind):
    if (not value or value != value.strip() or len(value) > 800
            or not value.isprintable() or "�" in value or "\x60" in value):
        return False
    if kind in {"cell", "unit"}:
        return bool(_canonical(value, kind)) and value.lower() != "total"
    if kind == "formula":
        if "$" in value or not re.search(r"[a-zA-Z0-9α-ωΑ-Ω]", value):
            return False
        depth = 0
        for char in re.sub(r"\\[{}]", "", value):
            depth += (char == "{") - (char == "}")
            if depth < 0:
                return False
        if depth or re.search(r"\\(?:input|include|href|url|html|write|def|newcommand|catcode)", value):
            return False
    return True


def validate_answer(answer: str, batch: Batch) -> list[dict]:
    """Check the protocol only. The caller still needs to verify content against the PDF."""
    if not isinstance(answer, str) or len(answer) > 8192:
        raise ValueError("Invalid answer size")
    obj = json.loads(answer, object_pairs_hook=_unique)
    if not isinstance(obj, dict) or set(obj) != {"items"} or not isinstance(obj["items"], list):
        raise ValueError("Expected one items array")
    expected = {v["id"]: v["kind"] for v in batch.instruction()["items"]}
    result = {}
    for row in obj["items"]:
        if not isinstance(row, dict) or set(row) != {"id", "status", "value"}:
            raise ValueError("Unexpected fields")
        rid, status, value = row["id"], row["status"], row["value"]
        if not isinstance(rid, str) or rid not in expected or rid in result:
            raise ValueError("Unexpected or duplicate region")
        if status not in ("ok", "uncertain", "unreadable") or not isinstance(value, str):
            raise ValueError("Invalid review result")
        if status == "ok" and not _valid(value, expected[rid]):
            raise ValueError("Invalid transcription")
        if status != "ok" and value:
            raise ValueError("Ambiguous results must abstain")
        result[rid] = row
    if result.keys() != expected.keys():
        raise ValueError("Missing region")
    return [result[rid] for rid in expected]


def _api_error(message, obj):
    # Report numeric diagnostics without forwarding service text, credentials or headers.
    if isinstance(obj, dict) and type(obj.get("code")) is int:
        message += f" (code {obj['code']})"
    return ReviewError(message)


def _check_response(response):
    if response.status_code != 200:
        try:
            body = response.json()
        except ValueError:
            body = None
        raise _api_error(f"HTTP {response.status_code}", body)


def _upload(session, cfg, image):
    with session.post(cfg.base + "/v1/files/upload",
                      headers={"Authorization": "Bearer " + cfg.token},
                      files={"file": ("region.png", image, "image/png")},
                      allow_redirects=False, timeout=(5, 30)) as response:
        _check_response(response)
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("code", 0) != 0:
            raise _api_error("File upload rejected", payload)
        data = payload.get("data")
        fid = data.get("id") if isinstance(data, dict) else None
        if not isinstance(fid, str) or not fid.strip():
            raise ReviewError("Missing file ID")
        return fid


def _stream(response, receipt):
    _check_response(response)
    if getattr(response, "headers", {}).get("Content-Type", "").lower().startswith("application/json"):
        raise _api_error("Expected Coze event stream", response.json())
    event, answers = "", []
    started = time.monotonic()
    size = 0
    for raw in response.iter_lines():
        size += len(raw)
        if size > 512_000 or time.monotonic()-started > 90:
            raise ReviewError("Stream limit exceeded")
        line = raw.decode("utf-8")
        if line.startswith("event:"):
            event = line[6:].strip()
        elif not line:
            event = ""
        elif line.startswith("data:"):
            data = line[5:].strip()
            if data in {"[DONE]", '"[DONE]"'}:
                break
            obj = json.loads(data)
            if not isinstance(obj, dict) or obj.get("code", 0) != 0:
                raise _api_error("Coze returned an error", obj)
            if event in {"conversation.chat.failed", "conversation.chat.requires_action",
                         "conversation.chat.canceled", "error"}:
                raise ReviewError("Unsuccessful chat")
            if event == "conversation.message.completed" and obj.get("type") == "answer":
                answers.append(obj.get("content"))
            if event == "conversation.chat.completed":
                if obj.get("status") != "completed":
                    raise ReviewError("Chat not completed")
                if isinstance(obj.get("id"), str):
                    receipt["chat_id"] = obj["id"]
                usage = obj.get("usage")
                if isinstance(usage, dict):
                    receipt["usage"] = {k: usage[k] for k in ("input_count", "output_count", "token_count")
                                        if type(usage.get(k)) is int and usage[k] >= 0}
                if len(answers) != 1:
                    raise ReviewError("Expected one complete answer")
                return answers[0]
    raise ReviewError("Incomplete stream")


def _call(session, cfg, batch, receipt):
    instruction = json.dumps(batch.instruction(), separators=(",", ":"))
    parts = [{"type": "text", "text": instruction}]
    receipt["stage"] = "upload"
    for image in batch.images:
        parts.append({"type": "image", "file_id": _upload(session, cfg, image)})
    body = {"bot_id": cfg.bot, "user_id": "pdf_" + uuid4().hex,
            "stream": True, "auto_save_history": False,
            "additional_messages": [{"role": "user", "type": "question",
                                     "content_type": "object_string", "content": json.dumps(parts)}]}
    receipt["stage"] = "chat"
    with session.post(cfg.base + "/v3/chat", json=body, stream=True, allow_redirects=False,
                      headers={"Authorization": "Bearer " + cfg.token, "Accept": "text/event-stream"},
                      timeout=(5, 45)) as response:
        answer = _stream(response, receipt)
        receipt["stage"] = "validate"
        if isinstance(answer, str):
            receipt["answer_sha256"] = sha256(answer.encode()).hexdigest()
        items = validate_answer(answer, batch)
        receipt["stage"] = "complete"
        return items


def receipt_key(cfg, batch):
    # Cache by transmitted content + bot version, independent of local file name and position.
    key = [cfg.base, cfg.bot, cfg.revision, batch.instruction(),
           [sha256(im).hexdigest() for im in batch.images]]
    return sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()


def _once(session, cfg, batch, cache, retry_failed=False):
    digest = receipt_key(cfg, batch)
    record = cache / (digest + ".json")
    # A manual retry can retire a *known failure* only. An interrupted
    # pending chat can still be billed: never evict that claim automatically.
    if retry_failed and record.is_file():
        guard = record.with_suffix(".retry")
        try:
            guard.mkdir()
        except FileExistsError:
            raise ReviewError("Retry already claimed") from None
        try:
            if json.loads(record.read_text(encoding="utf8")).get("state") == "failed":
                record.rename(cache / f"{digest}.{uuid4().hex}.failed")
        finally:
            guard.rmdir()
    try:
        # Atomic claim before any upload. A timeout or crash might still have been billed.
        with record.open("x", encoding="utf-8") as out:
            json.dump({"state": "pending"}, out)
    except FileExistsError:
        try:
            saved = json.loads(record.read_text(encoding="utf-8"))
            if not isinstance(saved, dict) or saved.get("state") != "review":
                raise ReviewError(f"Unresolved prior attempt. Check {record} before resubmitting.")
            saved["items"] = validate_answer(json.dumps({"items": saved.get("items")}), batch)
        except (ValueError, RecursionError):
            raise ReviewError(f"Invalid or pending receipt: {record}") from None
        return dict(saved, cached=True, receipt=digest)
    receipt = {"state": "failed", "revision": cfg.revision, "usage": {}}
    started = time.monotonic()
    try:
        receipt["items"] = _call(session, cfg, batch, receipt)
        receipt["state"] = "review"
    except ReviewError as exc:
        receipt["error"] = str(exc)
    except (ValueError, RecursionError):
        receipt["error"] = "Invalid JSON or transcription"
    except OSError:  # Includes requests.RequestException. Do not echo headers or response bodies.
        receipt["error"] = "Transport failure"
    finally:
        receipt["elapsed_ms"] = round(1000*(time.monotonic()-started))
        tmp = record.with_suffix(".tmp")
        tmp.write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
        tmp.replace(record)
    return dict(receipt, cached=False, receipt=digest)


def submit(batches, *, confirm: str, cache: Path, retry_failed: bool = False) -> list[dict]:
    """Send prepared batches, stopping on failure. Retries require an explicit opt-in."""
    batches = tuple(batches)
    if not 1 <= sum(len(b.targets) for b in batches) <= MAX_TARGETS:
        raise ReviewError("Region budget exceeded")
    counts = {"single": (1, 1), "multi": (2, 2), "left_right": (2, 1),
              "top_bottom": (2, 1), "grid_2x2": (4, 1)}
    for b in batches:
        if any(info.warnings for info in b.crop_info):
            raise ReviewError("Flagged automatic crop. Review it and select a clean box before uploading.")
        if (counts.get(b.layout) != (len(b.targets), len(b.images)) or len(b.images) != len(b.sizes)
                or sum(map(len, b.images)) > MAX_BYTES or sum(w*h for w, h in b.sizes) > MAX_PIXELS
                or any(not im.startswith(b"\x89PNG\r\n\x1a\n") for im in b.images)):
            raise ReviewError("Invalid batch or upload budget exceeded")
    if confirm != preview_id(batches):
        raise ReviewError("Preview mismatch. Review the current preview first.")
    cfg = Settings.configured()
    import requests
    cache.mkdir(parents=True, exist_ok=True)
    results = []
    with requests.Session() as session:
        for batch in batches:
            row = _once(session, cfg, batch, cache, retry_failed)
            results.append({**row, "source": batch.manifest()})
            if row["state"] != "review":
                break
    return results
