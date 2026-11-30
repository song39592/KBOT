from __future__ import annotations

import re
import unittest
from pathlib import Path

from common.mcq_answers import correct_indices
from common.quiz_engine import (
    FocusFact,
    QuizUnavailableError,
    _bounded_false_contradiction,
    _false_variant,
    _usable_fact,
    _usable_true_false_fact,
    local_quiz,
    validate_grounding,
)
from knowledge_service.document_parser import (
    explicit_term_pairs,
    fact_sentences,
    parse_document,
    split_chunks,
)
from knowledge_service.retrieval import fingerprint


APP_ROOT = Path(__file__).resolve().parents[1]
REAL_PDF = (
    APP_ROOT.parent
    / ".venv"
    / "vm_acceptance_transfer"
    / "ELEC6081_Ch-3 Spectral estimation_unlocked.pdf"
)


def _quality_issues(value: object, *, allow_question: bool = False) -> list[str]:
    """Independent learner-visible checks, deliberately not using engine guards."""
    raw_text = str(value or "")
    text = " ".join(raw_text.split())
    lowered = text.casefold()
    issues: list[str] = []
    if any(0xE000 <= ord(char) <= 0xF8FF for char in text) or "\ufffd" in text or "\u25fc" in text:
        issues.append("unreadable glyph")
    if re.search(r"^column\s+\d+\s*:", text, re.IGNORECASE):
        issues.append("synthetic table label")
    if re.search(r"\b(?:diagram|figure)\s+is\s+not\s+(?:examined|assessed)\b", lowered):
        issues.append("assessment note")
    if re.search(r"\bbecause\s+\d+(?:\.\d+)*\.?$", lowered):
        issues.append("broken numbered reason")
    if re.search(r"\b(?:because|where|which|that|and|or|to|of|with|by|as)[.!?]?\s*$", lowered):
        issues.append("incomplete trailing connector")
    if lowered.startswith(("hence,", "therefore,", "thus,", "consequently,")):
        issues.append("transitional fragment")
    if re.search(r"\b(?:dr\.?\s+h\.?\s*c\.?\s+wu|elec6081|the university of hong kong)\b", lowered):
        issues.append("document furniture")
    if re.search(r"(?:^|\b)wu,\s*hku\b", lowered):
        issues.append("lecturer footer fragment")
    trailing_number = re.search(r"\s\d+\.$", text)
    if trailing_number and not re.search(
        r"\b(?:of|power\s+of|powers\s+of)$",
        text[: trailing_number.start()].rstrip(),
        re.IGNORECASE,
    ):
        issues.append("orphaned list number")
    if re.search(r"\b(?:larger\s+n\s+smaller\s+n|l\s+o\s+g\s+n|l\s+(?:i\s*t?|it)\s+m\s*[→-])\b", lowered):
        issues.append("damaged formula text")
    if re.search(r"\b(?:1(?:nd|rd|th)|2(?:st|rd|th)|3(?:st|nd|th)|[4-9](?:st|nd|rd))\b", lowered):
        issues.append("invalid ordinal")
    if re.search(r"\bnot\s+(?:\w+\s+){0,2}not\b", lowered):
        issues.append("double negation")
    if re.search(r"\bnot\s+unable\b", lowered):
        issues.append("semantic double negation")
    if "∑" in text and len(re.findall(r"(?<![A-Za-z])[A-Za-z](?![A-Za-z])", text)) >= 6:
        issues.append("dense extracted equation")
    if re.search(r"[!?]{2,}|,\s*\.$", text):
        issues.append("broken punctuation")
    if re.search(r" {2,}", raw_text):
        issues.append("repeated spaces")
    if re.match(r"^(?:can|could|may|might|must|should|would|enables?|decomposes?|extracts?|removes?|reconstructs?|divides?|computes?)\b", lowered):
        issues.append("subjectless fragment")
    if text.endswith("?") and not allow_question:
        issues.append("source question instead of fact")
    if re.search(r"^which statement correctly describes\s+(?:for|by|to|with)\b", lowered):
        issues.append("awkward MCQ subject")
    if any(text.count(left) != text.count(right) for left, right in (("(", ")"), ("[", "]"), ("{", "}"))):
        issues.append("unbalanced delimiters")
    return issues


def _explanation_affirms_option(explanation: object, option: object) -> bool:
    body = " ".join(str(explanation or "").split()).casefold()
    phrase = re.sub(r"[\s.!?;,:]+$", "", " ".join(str(option or "").split()).casefold())
    if not body or not phrase:
        return False
    for match in re.finditer(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", body):
        start = max(body.rfind(mark, 0, match.start()) for mark in ".!?;\n") + 1
        ends = [body.find(mark, match.end()) for mark in ".!?;\n"]
        end = min((position for position in ends if position >= 0), default=len(body))
        remainder = body[start:match.start()] + body[match.end():end]
        if not re.search(r"\b(?:not|incorrect|wrong|false|unsupported|unlike|cannot|can't|isn't|aren't|doesn't)\b", remainder):
            return True
    return False


class RealPdfQuestionQualityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not REAL_PDF.exists():
            raise unittest.SkipTest(f"real acceptance PDF is unavailable: {REAL_PDF}")
        cls.pages = parse_document(REAL_PDF.read_bytes(), REAL_PDF.name)
        cls.terms = explicit_term_pairs(cls.pages)
        cls.chunks = []
        for index, item in enumerate(split_chunks(cls.pages)):
            facts = [
                {"text": fact, "fact_key": f"F-{fingerprint(fact)}"}
                for fact in fact_sentences(item["text"])
            ]
            cls.chunks.append(
                {
                    **item,
                    "chunk_id": f"real:{index:05d}",
                    "document_id": "real-elec6081",
                    "source_file": REAL_PDF.name,
                    "chapter_id": f"real:{item['chapter']}",
                    "section_id": f"real:{item['section']}",
                    "knowledge_key": f"K-{fingerprint(item['text'])}",
                    "facts": facts,
                }
            )

    def _focuses(self):
        for chunk in self.chunks:
            for fact in chunk["facts"]:
                yield FocusFact(fact["text"], fact["fact_key"], chunk)

    def test_every_stored_fact_is_safe_to_consider_for_assessment(self):
        failures = []
        for focus in self._focuses():
            issues = _quality_issues(focus.text)
            if issues:
                failures.append((focus.chunk["page"], focus.chunk["section"], issues, focus.text))

        self.assertEqual(failures, [])

    def test_numbered_lists_preserve_complete_course_statements(self):
        facts_by_page = {
            page: [focus.text for focus in self._focuses() if focus.chunk["page"] == page]
            for page in (22, 30, 33, 34, 38)
        }

        self.assertIn(
            "If D = M / 2 , the overlap is said to be 50%; If D = 0 , the overlap is said to be 0%.",
            facts_by_page[22],
        )
        self.assertIn(
            "For slow wave, the exact interval is often not required, a good estimate of its frequency content can be obtained using large-scale CWT.",
            facts_by_page[30],
        )
        self.assertIn(
            "Wavelet can be used to remove noise from signal (Procedure).",
            facts_by_page[33],
        )
        self.assertIn(
            "IMF is a function with the same number of extrema and zero crossings, with its envelopes being symmetric with respect to zero.",
            facts_by_page[34],
        )
        self.assertIn(
            "Wiener filter: remove noise by minimizing the difference between the desired signal and the actual output signal (Can be applied to spectral estimation).",
            facts_by_page[38],
        )
        all_facts = [fact for facts in facts_by_page.values() for fact in facts]
        self.assertFalse(any("because but" in fact or fact.startswith("threshold;") for fact in all_facts))

        self.assertFalse(any("repeat steps 1-4" in fact for fact in facts_by_page[34]))
        procedure = "The algorithm repeats steps 1-4 when the criterion is not satisfied."
        false_variant = _false_variant(procedure, "procedure-range")
        self.assertIsNotNone(false_variant)
        self.assertIn("steps 1-4", false_variant)

    def test_deictic_and_procedure_fragments_are_not_true_false_candidates(self):
        rejected = [
            "This can be well achieved by small-scale CWT with good time-resolution.",
            "For filters, that means the filter coefficients can vary with time.",
            "Subtract them to obtain the mean envelope.",
            "Terminate the algorithm when adjacent components are smaller than tolerance.",
        ]

        self.assertTrue(all(not _usable_true_false_fact(text) for text in rejected))
        self.assertFalse(any("l iT m" in focus.text for focus in self._focuses()))

    def test_every_eligible_true_false_item_is_coherent_and_grounded(self):
        failures = []
        eligible = 0
        false_items = 0
        for focus in self._focuses():
            if not _usable_true_false_fact(focus.text):
                continue
            eligible += 1
            for correct_index in (0, 1):
                if correct_index == 1 and _false_variant(focus.text, focus.fact_key) is None:
                    continue
                if correct_index == 1:
                    false_items += 1
                try:
                    quiz, _citations = local_quiz(
                        "true_false",
                        focus,
                        self.chunks,
                        self.terms,
                        true_false_correct_index=correct_index,
                    )
                    validate_grounding(quiz, self.chunks, self.terms, focus)
                    issues = _quality_issues(quiz["question"])
                    if correct_index == 0 and quiz["question"] != quiz["explanation"]:
                        issues.append("true item differs from evidence")
                    if correct_index == 1 and not _bounded_false_contradiction(
                        quiz["question"], quiz["explanation"]
                    ):
                        issues.append("false item is not a bounded contradiction")
                    if quiz["correct_index"] != correct_index:
                        issues.append("wrong private answer index")
                    if issues:
                        failures.append((focus.chunk["page"], issues, focus.text, quiz["question"]))
                except Exception as exc:  # report the whole corpus in one RED run
                    failures.append((focus.chunk["page"], [type(exc).__name__, str(exc)], focus.text, ""))

        self.assertGreater(eligible, 10)
        self.assertGreater(false_items, 5)
        self.assertEqual(failures, [])

    def test_every_constructible_local_mcq_has_readable_grounded_answers(self):
        failures = []
        generated = 0
        for focus in self._focuses():
            if not _usable_fact(focus.text):
                continue
            try:
                quiz, _citations = local_quiz("mcq", focus, self.chunks, self.terms)
            except QuizUnavailableError:
                continue
            generated += 1
            try:
                validate_grounding(quiz, self.chunks, self.terms, focus)
            except Exception as exc:
                failures.append((focus.chunk["page"], [type(exc).__name__, str(exc)], focus.text, quiz))
                continue
            options = [" ".join(str(option).split()) for option in quiz.get("options") or []]
            issues = _quality_issues(quiz.get("question"), allow_question=True)
            for option in options:
                issues.extend(_quality_issues(option))
            option_identities = {
                re.sub(r"[\s.!?;,:]+$", "", option.casefold()) for option in options
            }
            if len(options) < 2 or len(option_identities) != len(options):
                issues.append("options are missing or duplicated")
            try:
                expected = correct_indices(quiz)
            except ValueError:
                expected = []
                issues.append("invalid private answer index set")
            select_all = bool(re.search(r"\b(?:select|choose)\s+all\b", str(quiz.get("question")), re.I))
            if (len(expected) > 1) != select_all:
                issues.append("answer-mode instruction does not match private key")
            explanation = " ".join(str(quiz.get("explanation") or "").split()).casefold()
            for index in expected:
                if not _explanation_affirms_option(explanation, options[index]):
                    issues.append(f"explanation omits correct option {index}")
            if issues:
                failures.append((focus.chunk["page"], issues, focus.text, quiz))

        self.assertGreater(generated, 5)
        self.assertEqual(failures, [])


if __name__ == "__main__":
    unittest.main()
