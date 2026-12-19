"""OCR regression tests do not require a model or network access."""
import os
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image
from pypdf import PdfWriter
from io import BytesIO

from knowledge_service import document_parser as parser
from knowledge_service.pdf_layout import PdfRegion
from knowledge_service.pdf_ocr import Line, PdfOcr, _areas, _keep, _reading_order, open_pdf_ocr, paragraphs


def empty_pdf():
    writer = PdfWriter()
    writer.add_blank_page(width=500, height=500)
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


class OcrTests(unittest.TestCase):
    def test_default_off_and_missing_model(self):
        with patch.dict(os.environ, {}, clear=True), open_pdf_ocr() as engine:
            self.assertIsNone(engine)
        with patch.dict(os.environ, {"KBOT_PDF_OCR": "tesseract"}, clear=True):
            with self.assertLogs("knowledge_service.pdf_ocr", "WARNING"), open_pdf_ocr() as engine:
                self.assertIsNone(engine)

    def test_original_blank_page_can_hold_searchable_but_unverified_text(self):
        engine = Mock()
        text = "The graph displays the frequency of the original signal."
        engine.regions.return_value = [PdfRegion("ocr", (10, 15, 250, 50), text, "test", .98)]
        with patch.object(parser, "open_pdf_ocr", return_value=nullcontext(engine)):
            pages = parser.parse_document(empty_pdf(), "scan.pdf")
        page, = pages
        self.assertEqual(page.page, 1)
        self.assertEqual(page.text, "[OCR] " + text)
        self.assertEqual(page.pdf_regions[-1].confidence, .98)
        chunk, = parser.split_chunks(pages)
        self.assertEqual(chunk["text"], page.text)
        self.assertEqual(parser.fact_sentences(page.text), [])
        self.assertEqual(parser.explicit_term_pairs(pages), [])

    def test_failure_preserves_native_text_and_blocks(self):
        native = "The signal has a continuous frequency spectrum."
        page = empty_pdf()
        engine = Mock()
        engine.regions.side_effect = RuntimeError("engine unavailable")
        with patch.object(parser, "layout_regions", return_value=[PdfRegion("text", (0, 0, 500, 500), native)]):
            with patch.object(parser, "open_pdf_ocr", return_value=nullcontext(None)):
                baseline = parser.parse_document(page, "test.pdf")
            with patch.object(parser, "open_pdf_ocr", return_value=nullcontext(engine)):
                with self.assertLogs("knowledge_service.document_parser", "WARNING"):
                    self.assertEqual(parser.parse_document(page, "test.pdf"), baseline)

    def test_mixed_document_preserves_native_chunk_and_separates_ocr(self):
        native = "The waveform has a periodic component in the time domain."
        suspect = "Frequency content is difficult to read accurately. " * 20
        blocks = (parser.ParsedBlock(native), parser.ParsedBlock(suspect, "ocr"))
        page = parser.ParsedPage(7, native + "\n[OCR] " + suspect, "c", "s", blocks)
        chunks = parser.split_chunks([page], chunk_size=350)
        self.assertEqual(chunks[0]["text"], native)
        self.assertGreater(len(chunks), 2)
        for chunk in chunks[1:]:
            self.assertTrue(chunk["text"].startswith("[OCR] "))
            self.assertLessEqual(len(chunk["text"]), 350)
            self.assertFalse(parser.fact_sentences(chunk["text"]))
        self.assertEqual(parser.fact_sentences(page.text), [native])

    def test_crop_dedup_and_position(self):
        box = {"x0": 60, "top": 70, "x1": 310, "bottom": 270}
        # Include actual foreground so this geometry test reaches the OCR stage.
        raster = Image.new("RGB", (1000, 1000), "white")
        raster.paste("black", (115, 125, 195, 145))
        page = SimpleNamespace(width=500, height=500, cropbox=(10, 20, 510, 520),
                               images=[box, box, dict(box, x1=80, bottom=80)],
                               to_image=lambda **kw: SimpleNamespace(original=raster))
        self.assertEqual(_areas(page, False), [(60, 70, 310, 270)])
        engine = PdfOcr(None, False)
        engine.recognize = Mock(return_value=[
            Line((10, 20, 210, 50), "Native title", .93),
            Line((10, 80, 210, 100), "Power spectrum", .97),
            Line((20, 130, 230, 150), "Power Spectrum", .99),
        ])
        region, = engine.regions(page, "Native title")
        self.assertEqual(region.bbox, (65, 110, 165, 120))
        self.assertEqual(region.text, "Power spectrum")

    def test_caption_columns_do_not_interleave(self):
        rows = [Line((x, y, x+210, y+20), text, .98) for x, y, text in [
            (20, 15, "Left caption begins here"), (350, 14, "Right caption begins here"),
            (20, 45, "left conclusion"), (350, 46, "right conclusion")]]
        ordered = _reading_order(rows, 620)
        self.assertEqual(paragraphs([PdfRegion("ocr", r.box, r.text) for r in ordered]),
                         ["Left caption begins here left conclusion", "Right caption begins here right conclusion"])

    def test_noise_and_formula_guards(self):
        for text in ("100", "f(x)=exp(-jwt)", "IMF", "https://example.com", "x@Signal"):
            self.assertFalse(_keep(Line((0, 0, 10, 10), text, .6 if text == "IMF" else .99)))
        self.assertTrue(_keep(Line((0, 0, 10, 10), "Frequency (Hz)", .96)))

    def test_rotated_axis_projects_back_to_original_image(self):
        raw = [Line((0, 0, 5, 5), str(i), .97) for i in range(10)]
        with patch("knowledge_service.pdf_ocr._tess_lines",
                   side_effect=[raw, [Line((30, 10, 80, 24), "Frequency", .98)]]):
            line, = PdfOcr(None, False).recognize(Image.new("RGB", (200, 100)))
        self.assertEqual(line.box, (10, 20, 24, 70))
        self.assertEqual(line.engine, "tesseract-90")

    def test_rapid_failure_retains_tesseract_labels(self):
        engine = PdfOcr(None, True)
        engine._diagram = Mock(side_effect=ImportError("no alternate engine"))
        label = Line((10, 5, 50, 20), "Antenna", .98)
        with patch("knowledge_service.pdf_ocr._tess_lines", return_value=[label]):
            with self.assertLogs("knowledge_service.pdf_ocr", "WARNING"):
                self.assertEqual(engine.recognize(Image.new("RGB", (100, 50))), [label])
        self.assertFalse(engine.hybrid)
