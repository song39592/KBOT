"""Regression checks for optional numeric OCR. No model or network required."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from knowledge_service import document_parser as parser
from knowledge_service.pdf_numeric import Patch, _check, _table, _total_matches
from knowledge_service.pdf_ocr import Line, PdfOcr, paragraphs


def decision(role, left, right, a=.94, b=.98, row=None, col=None):
    box = (0, 0, 20, 20) if row is None else (col*100, row*40, (col+1)*100, (row+1)*40)
    return _check(Patch(None, box, role, row, col), (left, a), (right, b))


def sample_page():
    # Foreground marks keep the mocked numeric table on the recognition path.
    raster = Image.new("RGB", (800, 600), "white")
    for y in (90, 120, 150):
        raster.paste("black", (105, y, 195, y+6))
    return SimpleNamespace(width=400, height=300, cropbox=(0, 0, 400, 300), page_number=4,
                           images=[dict(x0=50, top=40, x1=350, bottom=280)],
                           to_image=lambda **kw: SimpleNamespace(original=raster))


class NumericTests(unittest.TestCase):
    def test_strict_decimal_sign_prefix_and_units(self):
        for x, y in [("1227.60 MHz", "4227.60 MHz"), ("2.5 mW", "2.5 MW"),
                     ("-12.7 dB", "12.7 dB"), ("1.40 Hz", "1.4 Hz")]:
            check = decision("unit", x, y)
            self.assertFalse(check.text)
            self.assertEqual(check.reason, "disagreement")
        self.assertEqual(decision("unit", "6.01 GHz", "6.01GHz").text, "6.01 GHz")
        self.assertEqual(decision("unit", "−3.7 dB", "-3.7dB").text, "-3.7 dB")
        for x, y in [("5.03", "503"), ("0.008", "0.08"), (">42", "<42")]:
            self.assertFalse(decision("cell", x, y).text)
        self.assertEqual(decision("cell", "250 — 260", "250-260").text, "250-260")
        for x in ["1 2", "0..02", "five", "2 x 10^4", "1/3", "NaN", "1,320", "7\n8"]:
            self.assertFalse(decision("cell", x, x).text)

    def test_literal_caption_only(self):
        text = "Time step for K = 0.25"
        self.assertEqual(decision("caption", "(c) "+text, "(c)Time step for K =0.25").text, text)
        article = "Choose a value for X = 9"
        self.assertEqual(decision("caption", article, article).text, article)
        for x in ["n=10", "f(x) = 8", text+"/x", text+" + k", text+"^2", text+"Hz", text+"%"]:
            self.assertFalse(decision("caption", x, x).text)
        self.assertFalse(decision("caption", text, text.lower()).text)

    def test_scores_are_not_votes(self):
        for a, b in [(.70, 1), (.99, .82), (float("nan"), .92)]:
            self.assertEqual(decision("cell", "6", "6", a, b).reason, "low_score")

    def test_printed_total_must_match_rounded_sum(self):
        self.assertTrue(_total_matches(["0.008", "0.16", "1.56", "2.27", "0.96", "0.07"], "5.03"))
        for vs, printed in [(["2.35", "2.68"], "503"), (["", "1.3"], "1.3"),
                            (["2-3", "2"], "4"), ([], "0")]:
            self.assertFalse(_total_matches(vs, printed))

    def table(self, rows):
        readings = [decision("cell" if i else "header", value, value, row=i, col=j)
                    for i, row in enumerate(rows) for j, value in enumerate(row) if value is not None]
        return _table([], [0, 100, 200], list(range(0, len(rows)*40+1, 40)), readings)

    def test_grid_complete_rows_only_and_no_guessed_total(self):
        lines, checks = self.table([["Time (s)", "Power (W)"], ["01", "0.1"], ["02", None],
                                    ["03", "0.2"], ["total", "0.3"]])
        self.assertEqual([l.text for l in lines], ["Time (s) | Power (W)", "01 | 0.1", "03 | 0.2"])
        self.assertFalse(any(c.text for c in checks if c.row in (2, 4)))
        lines, checks = self.table([["Time (s)", "Power (W)"], ["01", "0.1"], ["02", "0.2"],
                                    ["total", "3"]])
        self.assertEqual(len(lines), 3)
        self.assertEqual(checks[-1].reason, "sum_mismatch")
        lines, checks = self.table([["Time (s)", "Power (W)"], ["01", "0.1"], ["02", "0.2"],
                                    ["total", "0.3"]])
        self.assertEqual(lines[-1].text, "total 0.3")

    def test_diagnostics_isolated_and_duplicate_rows_preserved(self):
        engine = PdfOcr(None, True, numeric=True)
        engine.recognize = Mock(return_value=[])
        readings = [decision("cell", "5.03", "503"), decision("cell", "42", "42")]
        rows = [Line((0, n*30, 250, n*30+30), s, .9, "numeric-row") for n, s in enumerate(
            ["1000-1500 | 6 | 0.31", "1000-1500 | 6 | 0.31", "1000-1500 | 6 | 031"])]
        with patch("knowledge_service.pdf_numeric.enhance", return_value=(rows, readings)):
            regions = engine.regions(sample_page(), "1000-1500 | 6 | 031")
        self.assertEqual(regions[0].bbox, (50, 40, 60, 50))
        self.assertEqual(paragraphs(regions), [r.text for r in rows])
        blocks = tuple(parser.ParsedBlock(s, "ocr") for s in paragraphs(regions))
        text = "\n".join("[OCR] " + b.text for b in blocks)
        page = parser.ParsedPage(4, text, "ch", "sec", blocks, tuple(regions))
        chunks = parser.split_chunks([page])
        self.assertTrue(chunks)
        self.assertFalse(any(parser.fact_sentences(c["text"]) for c in chunks))
        self.assertNotIn("503", str(chunks))
        self.assertNotIn("42", str(chunks))

    def test_optional_failure_preserves_hybrid_output(self):
        engine = PdfOcr(None, True, numeric=True)
        engine.recognize = Mock(return_value=[Line((0, 10, 90, 25), "Signal", .96)])
        with patch("knowledge_service.pdf_numeric.enhance", side_effect=ImportError("optional")):
            with self.assertLogs("knowledge_service.pdf_ocr", "WARNING"):
                self.assertEqual(paragraphs(engine.regions(sample_page(), "")), ["Signal"])

    def test_non_numeric_modes_do_not_call_extension(self):
        for hybrid in [False, True]:
            engine = PdfOcr(None, hybrid)
            engine.recognize = Mock(return_value=[])
            with patch("knowledge_service.pdf_numeric.enhance") as extra:
                engine.regions(sample_page(), "")
                extra.assert_not_called()
