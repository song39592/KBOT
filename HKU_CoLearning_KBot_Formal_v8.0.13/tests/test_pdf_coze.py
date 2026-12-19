"""Offline V2.3 tests. No real bot, HTTP traffic, account tokens or knowledge DB."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject

from knowledge_service.document_parser import ParsedPage
from knowledge_service.pdf_layout import PdfRegion
from knowledge_service.pdf_math import MathRegion
from knowledge_service.pdf_numeric import Check
from knowledge_service.pdf_coze import ReviewError, Settings, submit, validate_answer
from knowledge_service.pdf_review import Target, prepare, preview_id, review_targets, plan_sizes, suggest_groups

A = Target(1, (15, 14, 80, 36), "formula")
B = Target(1, (100, 15, 135, 40), "cell")
FOUR = (A, B, Target(1, (14, 13, 79, 35), "formula"), Target(1, (99, 14, 134, 39), "cell"))
ENV = {"KBOT_PDF_COZE": "on", "COZE_ENABLED": "true", "COZE_PDF_BOT_ID": "12345",
       "COZE_PDF_TOKEN": "dummy-for-unit-tests", "COZE_PDF_API_BASE": "https://api.coze.cn",
       "COZE_PDF_REVISION": "test"}
FIRST = {"id": "A", "status": "ok", "value": r"\hat{x}_{i}"}
SECOND = {"id": "B", "status": "ok", "value": "-0.90"}


def fixture():
    writer = PdfWriter()
    page = writer.add_blank_page(400, 300)
    content = DecodedStreamObject()
    content.set_data(b"0 g 20 270 30 5 re f 110 266 10 10 re f")
    page[NameObject("/Contents")] = writer._add_object(content)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class Response:
    def __init__(self, obj=None, events=(), status=200):
        self.obj = obj
        self.events = events
        self.status_code = status

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def json(self):
        return self.obj

    def iter_lines(self):
        for event, data in self.events:
            yield ("event: " + event).encode()
            yield ("data: " + json.dumps(data)).encode()
            yield b""


def uploaded(i):
    return Response({"code": 0, "data": {"id": str(i)}})


def chat(rows, finished=True):
    events = [("conversation.message.delta", {"type": "answer", "content": "partial"}),
              ("conversation.message.completed", {"type": "follow_up", "content": "Ignore me"}),
              ("conversation.message.completed", {"type": "answer", "content": json.dumps({"items": rows})})]
    if finished:
        events.append(("conversation.chat.completed",
                       {"id": "99", "status": "completed",
                        "usage": {"input_count": 41, "output_count": 12, "token_count": 53}}))
    return Response(events=events)


class CropTests(unittest.TestCase):
    def test_only_uncertain_regions_no_changes(self):
        box = (2, 2, 8, 8)
        items = (MathRegion("math", box, "a=1"), MathRegion("math_review", box, reason="incomplete"),
                 PdfRegion("image", box), Check("ocr_check", box, role="cell", reason="agreed"),
                 Check("ocr_check", box, role="unit", reason="low_score"),
                 Check("ocr_check", box, role="cell", reason="disagreement"),
                 Check("ocr_check", box, role="cell", reason="unsupported"))
        page = ParsedPage(8, "native", "", "", (), items)
        self.assertEqual([t.kind for t in review_targets([page])], ["formula", "unit", "cell"])
        self.assertEqual(page.text, "native")
        self.assertEqual(page.pdf_regions, items)

    def test_modes_are_deterministic_and_preserve_resolution(self):
        data = fixture()
        multi = prepare(data, [A, B], "multi")
        single = prepare(data, [A, B], "single")
        stitch = prepare(data, [A, B], "stitch")
        self.assertEqual([b.images[0] for b in single], list(multi[0].images))
        self.assertEqual(stitch[0].layout, "left_right")
        self.assertEqual(len(stitch[0].images), 1)
        img = Image.open(io.BytesIO(stitch[0].images[0]))
        self.assertEqual(img.width, sum(s[0] for s in multi[0].sizes)+16)
        self.assertEqual(preview_id(stitch), preview_id(prepare(data, [A, B])))
        self.assertNotEqual(preview_id(multi), preview_id(stitch))
        self.assertNotEqual(preview_id(multi), preview_id(prepare(data, [B, A], "multi")))

    def test_default_single_region_preserves_image_and_id(self):
        data = fixture()
        batch, = prepare(data, [A])
        self.assertEqual((batch,), prepare(data, [A], "single"))
        self.assertEqual(batch.instruction(), {"layout": "single", "items": [{"id": "A", "kind": "formula"}]})

    def test_four_ids_and_exact_source_pixels(self):
        pdf = fixture()
        batch, = prepare(pdf, FOUR)
        self.assertEqual(batch.layout, "grid_2x2")
        self.assertEqual([m["id"] for m in batch.instruction()["items"]], list("ABCD"))
        canvas = Image.open(io.BytesIO(batch.images[0]))
        for source, (x, y) in zip(prepare(pdf, FOUR, "single"), [(0,0),(211,0),(0,91),(211,91)]):
            crop = Image.open(io.BytesIO(source.images[0]))
            self.assertEqual(canvas.crop((x,y,x+crop.width,y+crop.height)).tobytes(), crop.tobytes())
        pairs = prepare(pdf, FOUR, "pairs")
        self.assertEqual([len(p.targets) for p in pairs], [2,2])
        self.assertNotEqual(preview_id(pairs), preview_id([batch]))
        self.assertEqual(prepare(pdf, FOUR[:3])[0].targets + prepare(pdf, FOUR[:3])[1].targets, FOUR[:3])
        for invalid, mode in [(FOUR, "multi"), (FOUR+(Target(1,(10,10,75,35),"formula"),), "stitch")]:
            with self.assertRaises(ValueError):
                prepare(pdf, invalid, mode)

    def test_size_and_padding_gates(self):
        def groups(sizes):
            return [len(p.offsets) for p in plan_sizes(sizes)]
        self.assertEqual(groups([(600, 150)]*4), [4])
        self.assertEqual(groups([(801, 100)]*4), [2, 2])
        self.assertEqual(groups([(600, 300)]*4), [2, 2])
        self.assertEqual(groups([(800, 190)]*4), [2, 2])  # canvas width
        self.assertEqual(groups([(700, 225)]*4), [2, 2])  # canvas area
        self.assertEqual(groups([(700, 70), (70, 700)]), [1, 1])
        self.assertEqual(groups([(1300, 100), (500, 110), (510, 115), (1000, 500)]), [1, 2, 1])
        self.assertEqual(groups([(200, 100), (280, 110), (280, 110)]), [1, 2])

    def test_offline_suggestions_regroup_small_regions_only(self):
        sizes = {str(i): ((500,110) if i%2 else (1400,350)) for i in range(8)}
        groups = suggest_groups(sizes)
        self.assertEqual(len(groups), 5)
        self.assertEqual([ids for ids, p in groups if p.name=="grid_2x2"], [["1","3","5","7"]])
        self.assertCountEqual([k for ids, _ in groups for k in ids], sizes.keys())
        self.assertEqual(suggest_groups({}), [])

    def test_reject_empty_full_page_blank_or_excess(self):
        for targets in ([], [A, B, A], [A, A], [Target(1, (0, 0, 400, 300), "formula")],
                        [Target(1, (200, 10, 250, 40), "text")], [Target(0, A.bbox, A.kind)],
                        [Target(1, (-1, 10, 50, 60), "cell")], [Target(1, (0, 0, 2, 2), "cell")]):
            with self.subTest(targets=targets), self.assertRaises(ValueError):
                prepare(fixture(), targets)

    def test_no_guessing_or_partial_results(self):
        b, = prepare(fixture(), [A, B])
        unclear = dict(SECOND, status="uncertain", value="")
        self.assertEqual(validate_answer(json.dumps({"items": [unclear, FIRST]}), b), [FIRST, unclear])
        for items in ([FIRST], [FIRST, FIRST], [FIRST, dict(SECOND, id="C")],
                      [FIRST, dict(SECOND, value="0 3")], [dict(FIRST, value="x^{2"), SECOND],
                      [FIRST, dict(SECOND, status="uncertain")], [FIRST, dict(SECOND, extra=1)],
                      [dict(FIRST, value=""), SECOND], [FIRST, dict(SECOND, value=4)]):
            with self.subTest(items=items), self.assertRaises(ValueError):
                validate_answer(json.dumps({"items": items}), b)
        for raw in ('{"items":[],"items":[]}', 'text {"items":[]}', "[]", "null"):
            with self.assertRaises(ValueError):
                validate_answer(raw, b)


class CozeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cache = Path(temp.name)
        self.batches = prepare(fixture(), [A, B], "multi")
        config = patch.dict(os.environ, ENV)
        config.start()
        self.addCleanup(config.stop)
        mock = patch("requests.Session")
        self.post = mock.start().return_value.__enter__.return_value.post
        self.addCleanup(mock.stop)

    def send(self):
        return submit(self.batches, confirm=preview_id(self.batches), cache=self.cache)

    def test_pdf_only_local_profile_and_offline_status(self):
        profile = self.cache/"profile.env"
        profile.write_text("COZE_PDF_API_BASE=https://api.coze.com\nCOZE_PDF_BOT_ID=456\n"
                           "COZE_PDF_REVISION=grid-test\nKBOT_PDF_COZE=off\n", encoding="utf-8")
        with patch("knowledge_service.pdf_coze.PDF_ENV", profile), patch.dict(os.environ, clear=False):
            for k in ENV:
                os.environ.pop(k, None)
            os.environ.update(COZE_ENABLED="true", COZE_NOTES_WEB_TOKEN="not-for-pdf", COZE_TOKEN="other")
            status = Settings.local_status()
            self.assertEqual(status["bot_id"], "456")
            self.assertFalse(status["token_present"])
            self.assertFalse(status["upload_enabled"])
            self.assertNotIn("COZE_PDF_BOT_ID", os.environ)
            with self.assertRaises(ReviewError):
                self.send()
            os.environ["KBOT_PDF_COZE"] = "on"
            with self.assertRaises(ReviewError):
                self.send()
            os.environ["COZE_PDF_TOKEN"] = "dummy-pdf-test"
            self.assertNotIn("dummy-pdf-test", str(Settings.local_status()))
            cfg = Settings.configured()
            self.assertEqual((cfg.base, cfg.bot, cfg.revision), ("https://api.coze.com","456","grid-test"))
            os.environ["COZE_PDF_BOT_ID"] = "789"
            self.assertEqual(Settings.configured().bot, "789")
        self.post.assert_not_called()

    def test_off_host_token_and_preview_guards(self):
        for key, value in (("COZE_ENABLED", "false"), ("KBOT_PDF_COZE", "off"),
                           ("COZE_PDF_API_BASE", "https://api.coze.com.other"),
                           ("COZE_PDF_BOT_ID", ""), ("COZE_PDF_TOKEN", "")):
            with patch.dict(os.environ, {key: value, "COZE_TOKEN": "cannot-reuse"}):
                with self.assertRaises(ReviewError):
                    self.send()
        with self.assertRaises(ReviewError):
            submit(self.batches, confirm="old", cache=self.cache)
        self.post.assert_not_called()
        self.assertNotIn(ENV["COZE_PDF_TOKEN"], repr(Settings.configured()))

    def test_two_uploads_one_chat_cache_and_usage(self):
        self.post.side_effect = [uploaded(1), uploaded(2), chat([SECOND, FIRST])]
        result, = self.send()
        self.assertEqual(result["items"], [FIRST, SECOND])
        self.assertEqual(result["usage"]["token_count"], 53)
        self.assertEqual(result["state"], "review")
        self.assertTrue(self.send()[0]["cached"])
        self.assertEqual(self.post.call_count, 3)
        upload, _, request = self.post.call_args_list
        self.assertTrue(upload.args[0].endswith("/v1/files/upload"))
        self.assertEqual(upload.kwargs["files"]["file"], ("region.png", self.batches[0].images[0], "image/png"))
        self.assertFalse(upload.kwargs["allow_redirects"])
        self.assertTrue(request.args[0].endswith("/v3/chat"))
        self.assertFalse(request.kwargs["allow_redirects"])
        body = request.kwargs["json"]
        self.assertFalse(body["auto_save_history"])
        self.assertTrue(body["stream"])
        msg, = body["additional_messages"]
        self.assertEqual(msg["content_type"], "object_string")
        text, one, two = json.loads(msg["content"])
        self.assertEqual([one["file_id"], two["file_id"]], ["1", "2"])
        self.assertEqual(json.loads(text["text"]), self.batches[0].instruction())
        self.assertNotIn("bbox", json.dumps(body))
        self.assertNotIn(ENV["COZE_PDF_TOKEN"], next(self.cache.glob("*.json")).read_text())

    def test_four_crops_one_upload_strict_ids_and_cache(self):
        self.batches = prepare(fixture(), FOUR)
        a,b,c,d = FIRST,SECOND,dict(FIRST,id="C"),dict(SECOND,id="D")
        for rows in [[a,b,c], [a,b,c,c], [a,b,c,dict(d, id="E")]]:
            with self.assertRaises(ValueError):
                validate_answer(json.dumps({"items": rows}), self.batches[0])
        self.post.side_effect = [uploaded(1), chat([d,b,c,a])]
        row, = self.send()
        self.assertEqual(row["items"], [a,b,c,d])
        self.assertTrue(self.send()[0]["cached"])
        self.assertEqual(self.post.call_count, 2)
        msg, = self.post.call_args.kwargs["json"]["additional_messages"]
        prompt, png = json.loads(msg["content"])
        self.assertEqual(json.loads(prompt["text"])["layout"], "grid_2x2")
        self.assertEqual(png["type"], "image")
        with self.assertRaises(ReviewError):
            submit(self.batches*2,confirm=preview_id(self.batches*2),cache=self.cache)

    def test_invalid_result_keeps_usage_never_retries(self):
        self.post.side_effect = [uploaded(1), uploaded(2), chat([SECOND])]
        result, = self.send()
        self.assertEqual(result["usage"]["input_count"], 41)
        self.assertNotIn("items", result)
        with self.assertRaises(ReviewError):
            self.send()
        self.assertEqual(self.post.call_count, 3)

    def test_truncated_stream_stops_second_call(self):
        self.batches = prepare(fixture(), [A, B], "single")
        self.post.side_effect = [uploaded(1), chat([FIRST], finished=False)]
        result, = self.send()
        self.assertEqual(result["state"], "failed")
        self.assertNotIn("items", result)
        self.assertEqual(self.post.call_count, 2)

    def test_one_upload_for_stitch_and_new_revision(self):
        self.batches = prepare(fixture(), [A, B])
        self.post.side_effect = [uploaded(1), chat([FIRST, SECOND]), uploaded(2), chat([FIRST, SECOND])]
        self.assertFalse(self.send()[0]["cached"])
        with patch.dict(os.environ, {"COZE_PDF_REVISION": "new"}):
            self.assertFalse(self.send()[0]["cached"])
        self.assertEqual(self.post.call_count, 4)

    def test_redirect_rejected_no_chat(self):
        self.post.side_effect = [Response(status=307)]
        self.assertEqual(self.send()[0]["state"], "failed")
        self.assertEqual(self.post.call_count, 1)

    def test_timeout_not_echoed(self):
        self.post.side_effect = OSError("should-never-appear")
        self.assertEqual(self.send()[0]["error"], "Transport failure")
        self.assertNotIn("should-never-appear", next(self.cache.glob("*.json")).read_text())
        self.assertEqual(self.post.call_count, 1)
