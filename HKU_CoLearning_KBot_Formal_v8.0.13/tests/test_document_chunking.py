from __future__ import annotations

import unittest
from pathlib import Path

from knowledge_service.document_parser import _table_row_blocks, _text_blocks, fact_sentences, parse_document, split_chunks


ROOT = Path(__file__).resolve().parents[1]
PDF = ROOT / "test_data" / "Ch-3_Enabling_Technologies_2025.pdf"


def _page(pages, number: int):
    return next(page for page in pages if page.page == number)


class DocumentChunkingTests(unittest.TestCase):
    def setUp(self):
        self.pages = parse_document(PDF.read_bytes(), PDF.name)
        self.chunks = split_chunks(self.pages)

    def test_bullet_slide_stays_in_one_chunk(self):
        chunks = [chunk for chunk in self.chunks if chunk["page"] == 12]

        self.assertEqual(len(chunks), 1)
        text = chunks[0]["text"]
        self.assertIn("Spinning Motion", text)
        self.assertIn("Conservation of Angular Momentum", text)
        self.assertIn("Precession", text)
        self.assertNotIn("Courtesy:", text)

    def test_table_page_becomes_sentence_like_row_chunks(self):
        page = _page(self.pages, 35)
        chunks = [chunk for chunk in self.chunks if chunk["page"] == 35]

        self.assertEqual(len(chunks), 2)
        self.assertEqual(page.blocks[0].text, "Celluar Network")
        self.assertTrue(all(block.kind != "heading" or block.text == "Celluar Network" for block in page.blocks))
        self.assertIn("Technology Type.", chunks[0]["text"])
        self.assertIn("Data Rates.", chunks[0]["text"])
        self.assertIn("Latency.", chunks[1]["text"])
        self.assertIn("Deployment.", chunks[1]["text"])

    def test_appendix_definitions_stay_grouped_by_topic(self):
        chunks = [chunk for chunk in self.chunks if chunk["page"] == 90]

        self.assertEqual(len(chunks), 2)
        self.assertIn("MSC (Mobile Switching Center)", chunks[0]["text"])
        self.assertIn("SGSN (Serving GPRS Support Node)", chunks[0]["text"])
        self.assertIn("Gr/Gs:", chunks[1]["text"])
        self.assertIn("Gi:", chunks[1]["text"])
        self.assertNotIn("Courtesy:", chunks[0]["text"])
        self.assertNotIn("Courtesy:", chunks[1]["text"])

    def test_black_square_pdf_bullets_are_separate_clean_facts(self):
        raw = (
            "2.2 Application of FFT\n"
            "◼ Discrete-time convolution is equivalent to multiplication in frequency\n"
            "domain.\n"
            "◼ Hence, one can compute FIR\n"
            "filtering by FFT."
        )

        blocks = _text_blocks(raw)
        facts = fact_sentences("\n".join(block.text for block in blocks))

        self.assertEqual(len(blocks), 3)
        self.assertEqual(blocks[0].kind, "heading")
        self.assertIn(
            "Discrete-time convolution is equivalent to multiplication in frequency domain.",
            facts,
        )
        self.assertNotIn("Hence, one can compute FIR filtering by FFT.", facts)
        self.assertTrue(all("◼" not in fact for fact in facts))

    def test_table_column_label_is_not_stored_as_a_quiz_fact(self):
        facts = fact_sentences(
            "Column 4: Can be implemented as filter banks.\n"
            "Uniform DFT filter banks use equally spaced center frequencies."
        )

        self.assertNotIn("Column 4: Can be implemented as filter banks.", facts)
        self.assertIn(
            "Uniform DFT filter banks use equally spaced center frequencies.",
            facts,
        )

    def test_merged_table_headers_are_applied_to_nearby_cells(self):
        table = [
            ["", "Continuous Wavelet Transform", "", "", "Discrete Wavelet Transform", ""],
            ["More computational expensive", None, None, "Can be implemented as filter banks", None, None],
        ]

        blocks = _table_row_blocks(table)

        self.assertEqual(
            blocks[0].text,
            "Continuous Wavelet Transform: More computational expensive. "
            "Discrete Wavelet Transform: Can be implemented as filter banks.",
        )
        self.assertNotIn("Column 4", blocks[0].text)

    def test_blank_merged_header_after_named_first_column_uses_nearby_header(self):
        table = [
            ["Method", "Advantage", "", "Cost"],
            ["DWT", "Good localization", "Filter-bank implementation", "Low"],
        ]

        blocks = _table_row_blocks(table)

        self.assertEqual(
            blocks[0].text,
            "DWT. Advantage: Good localization. "
            "Advantage: Filter-bank implementation. Cost: Low.",
        )
        self.assertNotIn("Column 3", blocks[0].text)

    def test_numbered_heading_with_trailing_dot_remains_a_heading(self):
        blocks = _text_blocks(
            "4.2. Discrete wavelet transform\n"
            "\u25fc The CWT is continuous-time convolution."
        )

        self.assertEqual(blocks[0].kind, "heading")

    def test_unreadable_formula_glyphs_and_exam_notes_are_not_facts(self):
        facts = fact_sentences(
            "The CWT value \uf0e6 \uf0f7 is continuous-time filtering.\n"
            "The diagram is not examined.\n"
            "Wavelets provide useful time-frequency localization."
        )

        self.assertEqual(facts, ["Wavelets provide useful time-frequency localization."])

    def test_numbered_reason_lead_is_not_stored_as_a_quiz_fact(self):
        damaged_lead = (
            "For biomedical signals that often have components that range from spikes "
            "to slow waves, CWTs can be put to good use because 1."
        )
        complete_reason = "We want to detect spikes only, but not the exact frequency content."

        facts = fact_sentences(f"{damaged_lead} {complete_reason}")

        self.assertNotIn(damaged_lead, facts)
        self.assertIn(complete_reason, facts)

    def test_numbered_procedure_steps_are_bullets_not_section_headings(self):
        blocks = _text_blocks(
            "4.3. Wavelet denoising\n"
            "Wavelet can be used to remove noise from signal.\n"
            "1. Apply DWT to the signal;\n"
            "2. Remove coefficients below the threshold;\n"
            "3. Reconstruct the signal using IDWT."
        )

        self.assertEqual(blocks[0].kind, "heading")
        self.assertEqual([block.kind for block in blocks[1:]], ["paragraph", "bullet", "bullet", "bullet"])
        self.assertEqual(blocks[2].text, "1. Apply DWT to the signal;")
        self.assertEqual(blocks[3].text, "2. Remove coefficients below the threshold;")
        self.assertEqual(blocks[4].text, "3. Reconstruct the signal using IDWT.")


if __name__ == "__main__":
    unittest.main()
