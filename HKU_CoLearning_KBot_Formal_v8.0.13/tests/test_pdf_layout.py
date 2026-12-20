"""End-to-end layout regressions, including synthetic PDFs without private course data."""
from __future__ import annotations

import io
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from knowledge_service.document_parser import fact_sentences, parse_document, split_chunks


def _pdf(*pages: str) -> bytes:
    writer = PdfWriter()
    fonts = DictionaryObject()
    for key, name in (("/F", "/Helvetica"), ("/B", "/Helvetica-Bold")):
        fonts[NameObject(key)] = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject(name),
        })
    for commands in pages:
        page = writer.add_blank_page(width=600, height=600)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
        stream = DecodedStreamObject()
        stream.set_data(commands.encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    data = io.BytesIO()
    writer.write(data)
    return data.getvalue()


GRID = """
40 320 300 80 re S
190 320 m 190 400 l S
40 360 m 340 360 l S
"""


class LayoutTests(unittest.TestCase):
    def test_mixed_page_keeps_captions_side_text_and_distinct_tables_once(self):
        table = GRID + """
        BT /B 14 Tf 50 375 Td (Method) Tj 150 0 Td (Cost) Tj ET
        BT /F 12 Tf 50 335 Td (Alpha) Tj 150 0 Td (Low) Tj ET
        """
        src = _pdf("""
        BT /B 18 Tf 40 540 Td (An illustrative title) Tj ET
        BT /F 12 Tf 40 430 Td (Evidence above the grid.) Tj ET
        BT /F 12 Tf 380 335 Td (A note beside the grid.) Tj ET
        """ + table + """
        BT /F 12 Tf 40 280 Td (Between the two grids.) Tj ET
        q 1 0 0 1 0 -170 cm
        """ + table.replace("Alpha", "Beta").replace("Low", "High") + """
        Q
        BT /F 12 Tf 40 110 Td (Closing remark below the grid.) Tj ET
        """)
        pages = parse_document(src, "grids.pdf")
        self.assertEqual(sum(r.kind == "table_row" for r in pages[0].pdf_regions), 2)
        for text in (pages[0].text, "\n".join(c["text"] for c in split_chunks(pages))):
            phrases = ["Evidence above", "Alpha. Cost: Low.", "A note beside", "Between the two",
                       "Beta. Cost: High.", "Closing remark"]
            self.assertTrue(all(text.count(phrase) == 1 for phrase in phrases), text)
            self.assertEqual([text.index(t) for t in phrases], sorted(text.index(t) for t in phrases))

    def test_unstyled_matrix_and_first_row_are_data(self):
        page, = parse_document(_pdf(GRID + """
        BT /F 14 Tf 50 375 Td (0) Tj 150 0 Td (1) Tj ET
        BT /F 14 Tf 50 335 Td (500) Tj 150 0 Td (0) Tj ET
        """), "matrix.pdf")
        self.assertEqual(page.text, "0 | 1\n500 | 0")
        self.assertEqual(split_chunks([page])[0]["text"], page.text)
        self.assertFalse(any(r.kind == "table_header" for r in page.pdf_regions))

    def test_two_columns_read_top_to_bottom_with_common_title_and_footer(self):
        page, = parse_document(_pdf("""
        300 180 m 300 470 l S
        BT /B 20 Tf 40 530 Td (Full width title above both columns) Tj ET
        BT /F 12 Tf 40 420 Td (First left line) Tj 300 0 Td (First right line) Tj ET
        BT /F 12 Tf 40 380 Td (Second left line) Tj 300 0 Td (Second right line) Tj ET
        BT /F 12 Tf 40 130 Td (Concluding line.) Tj ET
        """), "columns.pdf")
        self.assertEqual(page.text.splitlines(), [
            "Full width title above both columns", "First left line", "Second left line",
            "First right line", "Second right line", "Concluding line.",
        ])

    def test_short_title_and_unreadable_page_have_different_outputs(self):
        data = _pdf("BT /F 16 Tf 40 510 Td (Signal Overview) Tj ET", "",
                    "BT /F 16 Tf 40 510 Td (Third page title) Tj ET")
        pages = parse_document(data, "short.pdf")
        self.assertEqual([p.page for p in pages], [1, 2, 3])
        self.assertEqual([c["page"] for c in split_chunks(pages)], [1, 3])
        self.assertFalse(parse_document(_pdf(""), "empty.pdf"))
        self.assertFalse(split_chunks(parse_document(b"Signal Overview", "short.txt")))

    def test_layout_failure_keeps_original_text(self):
        data = _pdf("BT /F 16 Tf 40 510 Td (Evidence that must survive.) Tj ET")
        with patch("pdfplumber.page.Page.find_tables", side_effect=ValueError("broken edge")):
            with self.assertLogs("knowledge_service.pdf_layout", "WARNING"):
                page, = parse_document(data, "failed.pdf")
        self.assertEqual(page.text, "Evidence that must survive.")

    def test_repeated_flow_chart_labels_are_not_facts(self):
        text = "Antenna amplifier Filter Delay Locked Loops Delay Locked Loops Delay Locked Loops Comparator"
        self.assertEqual(fact_sentences(text), [])

    def test_isolated_formula_fragments_do_not_suppress_a_real_definition(self):
        self.assertEqual(fact_sentences("x t z e j 2 5 0 t z e j 2 1 0 0 t π π ( ) = +"), [])
        text = "The average of the six terms is M = (a + b + c + d + e + f) / 6."
        self.assertEqual(fact_sentences(text), [text])


LECTURE = Path(__file__).resolve().parents[2] / "ELEC6081_Ch-3 Spectral estimation(1).pdf"


@unittest.skipUnless(LECTURE.exists(), "optional local lecture sample")
class LectureLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pages = parse_document(LECTURE.read_bytes(), LECTURE.name)
        cls.pages = {p.page: p for p in pages}
        cls.chunks = split_chunks(pages)

    def test_column_order_and_table_context_survive_chunking(self):
        for n, phrases in {
            7: ["A vector can be written as a linear combination of different basis vectors",
                "A periodic signal can be written as a linear combination of different sinusoids"],
            8: ["Vector Space", "Basis vector are orthogonal", "Functional space", "Projection"],
            9: ["Aperiodic signals can be treated", "(CTFT)", "(DTFT)", "(DFT)", "All these transforms"],
            32: ["low pass and high pass filters", "need the extra low-pass filter",
                 "Discrete Wavelet Transform: Can be implemented as filter banks"],
        }.items():
            for text in (self.pages[n].text, " ".join(c["text"] for c in self.chunks if c["page"] == n)):
                with self.subTest(page=n):
                    text = " ".join(text.split())
                    self.assertTrue(all(text.count(phrase) == 1 for phrase in phrases), text)
                    self.assertEqual([text.index(t) for t in phrases], sorted(text.index(t) for t in phrases))
        self.assertNotIn("%5B", self.pages[32].text)
        self.assertEqual(sum(b.kind == "table_row" for b in self.pages[9].blocks), 3)

    def test_image_page_is_locatable_without_creating_fake_evidence(self):
        self.assertEqual(len(self.pages), 42)
        self.assertFalse(self.pages[37].text)
        self.assertTrue(any(r.kind == "image" and r.bbox[2] - r.bbox[0] > 500 for r in self.pages[37].pdf_regions))
        self.assertFalse(any(c["page"] == 37 for c in self.chunks))
        self.assertTrue(any(c["page"] == 35 and "EMG" in c["text"] for c in self.chunks))
