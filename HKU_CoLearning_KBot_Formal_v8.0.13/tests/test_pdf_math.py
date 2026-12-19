"""Geometric formula parsing and isolation from native assessment facts."""
from dataclasses import replace
import os
import unittest
from unittest.mock import patch
from io import BytesIO

from pypdf import PdfWriter
from knowledge_service.pdf_layout import PdfRegion
from knowledge_service import document_parser as dp
from knowledge_service.pdf_math import (
    Glyph, MathRegion, Uncertain, _compose, _glyph, _validate, _recover, _balanced,
)


def g(value, x, y=100, size=20):
    return Glyph(value, x, x+size*.5, y, size)


def blank():
    writer = PdfWriter()
    writer.add_blank_page(width=600,height=600)
    buf=BytesIO()
    writer.write(buf)
    return buf.getvalue()


class FormulaTests(unittest.TestCase):
    def test_reverse_drawing_order_and_scripts(self):
        glyphs = [g("x",0),g("i",10,104,11),g("2",10,91,11),g("=",22),g("a",38)]
        self.assertEqual(_compose(glyphs[::-1],[]), "x_{i}^{2}=a")

    def test_integral_limits(self):
        glyphs = [g("I",0),g("=",12),g("∫",27,103,23),g("a",37,108,11),
                  g("b",38,86,11),g("f",50),g("d",62),g("x",74)]
        self.assertEqual(_compose(glyphs,[]),"I=∫_{a}^{b}fdx")
        with self.assertRaises(Uncertain):
            _compose([q for q in glyphs if q.text!="a"],[])

    def test_summation(self):
        seq = [g("y",2),g("=",15),g("∑",34,103,24),g("j",32,117,11),
               g("=",38,117,11),g("1",44,117,11),g("N",36,80,11),g("x",53)]
        self.assertEqual(_compose(seq,[]),"y=∑_{j=1}^{N}x")

    def test_real_bar_required(self):
        seq=[g("a",0),g("=",13),g("b",30,88),g("c",30,115)]
        self.assertEqual(_compose(seq,[(26,95,45)]), r"a=\frac{b}{c}")
        with self.assertRaises(Uncertain):
            _compose(seq,[])
        with self.assertRaises(Uncertain):
            _compose(seq[:-1],[(26,95,45)])

    def test_nested_exponent(self):
        seq=[g("X",0),g("=",12),g("e",25),g("j",36,91,12),
             g("ω",44,91,12),g("k",51,94,8)]
        self.assertEqual(_compose(seq,[]),"X=e^{jω_{k}}")

    def test_math_alphabet_and_symbol_only(self):
        c = dict(text="𝑥",fontname="ABC+CambriaMath",bottom=50,y0=350,matrix=(1,0,0,1,10,354),
                 x0=10,x1=20,top=30,size=20)
        self.assertEqual(_glyph(c).text,"x")
        self.assertEqual(_glyph(dict(c,text="\uf057",fontname="ABC+SymbolMT")).text,"Ω")
        self.assertEqual(_glyph(dict(c,text="\uf057",fontname="ABC+Wingdings")).text,"\uf057")
        self.assertEqual(_glyph(dict(c,text="²")).text,"²")
        with self.assertRaises(Uncertain):
            _recover([dict(c,text="=",matrix=(0,1,-1,0,5))],[])

    def test_invalid_syntax(self):
        self.assertFalse(_balanced("f([x)]"))
        for text in ["x=a[[n]]", "x=", "x=1og(5)", "x=[2", "=b", "a==1"]:
            with self.assertRaises(Uncertain, msg=text):
                _validate(text)

    def test_realistic_cambria_vector_brackets(self):
        from knowledge_service.pdf_math import _cambria_brackets
        points=[(0,85),(4,85),(4,86),(1,86),(1,103),(4,103),(4,104),(0,104)]
        def shape(pts):
            return dict(fill=True, x0=0, x1=4, bottom=104, height=19,
                        path=[("m",pts[0])]+[("l",p) for p in pts[1:]]+[("h",)])
        curves=[shape(points),shape([(4-x,y) for x,y in points])]
        marks=list(_cambria_brackets(curves,(0,84,100,105),[g("n",6)]))
        self.assertEqual([m.text for m in marks],["[","]"])

    def test_sigma_without_limits_is_not_silently_changed(self):
        seq=[g("x",0),g("=",12),g("σ",24),g("1",35,105,11)]
        self.assertEqual(_compose(seq,[]),"x=σ_{1}")

    def test_native_text_is_preserved_and_model_not_required(self):
        title="Introduction to signal analysis"
        native = [PdfRegion("text",(0,0,500,500),title)]
        formula=MathRegion("math",(5,10,40,22),"x=a^{2}","pdf-geometry")
        review=replace(formula,kind="math_review",text="",reason="unsupported_glyph")
        with patch.dict(os.environ,{},clear=True),patch.object(dp,"layout_regions",return_value=native), \
                patch.object(dp,"formula_regions",return_value=[formula,review]) as engine:
            original=dp.parse_document(blank(),"x.pdf")
            engine.assert_not_called()
            os.environ["KBOT_PDF_MATH"]="structure"
            actual=dp.parse_document(blank(),"x.pdf")
        self.assertEqual(actual[0].section,original[0].section)
        self.assertEqual(actual[0].text, title+"\n[MATH] x=a^{2}")
        all_chunks=dp.split_chunks(actual)
        self.assertEqual(all_chunks[:-1],dp.split_chunks(original))
        self.assertEqual(all_chunks[-1]["text"],"[MATH] x=a^{2}")
        self.assertEqual(dp.fact_sentences(all_chunks[-1]["text"]),[])
        self.assertEqual(dp.explicit_term_pairs(original),dp.explicit_term_pairs(actual))

    def test_ocr_and_math_are_distinct(self):
        blocks=(dp.ParsedBlock("x=b_{k}", "math"),dp.ParsedBlock("Spectrum", "ocr"))
        page=dp.ParsedPage(8,"[OCR] Spectrum\n[MATH] x=b_{k}","Chapter","S",blocks)
        self.assertEqual([r["text"] for r in dp.split_chunks([page])],["[OCR] Spectrum","[MATH] x=b_{k}"])
        self.assertFalse(dp.fact_sentences("[MATH] Power is a measured energy rate in watts."))

    def test_failure_retains_native(self):
        native = [PdfRegion("text",(0,0,500,500),"A set of physical observations.")]
        with patch.dict(os.environ,{"KBOT_PDF_MATH":"structure","KBOT_PDF_OCR":"off"}), \
                patch.object(dp,"layout_regions",return_value=native), \
                patch.object(dp,"formula_regions",side_effect=ValueError("bad layout")), \
                self.assertLogs(dp.__name__, "WARNING"):
            self.assertEqual(dp.parse_document(blank(),"x.pdf")[0].text,native[0].text)
