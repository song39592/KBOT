"""Offline boundaries, selection, duplicate checks, permissions and OCR contracts."""
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import json
import os

from PIL import Image, ImageDraw, ImageOps
from knowledge_service import pdf_review as pr
from knowledge_service.pdf_crop import CropInfo, formula_complexity
from knowledge_service.pdf_transcription import check_formula
from knowledge_service.pdf_math import Glyph
from knowledge_service.pdf_coze import ReviewError, submit, validate_answer
from types import SimpleNamespace


def classify(chars, bars=(), changes=()):
    page = SimpleNamespace(chars=chars, lines=list(bars), rects=[], curves=[])
    return formula_complexity(page, CropInfo((0,0,720,200),changes=changes))


def char(text, x=20, y=40):
    return dict(text=text, x0=x, x1=x+10, top=y, bottom=y+20, size=20)


def bar(x):
    return dict(x0=x,x1=x+40,width=40,top=80,bottom=81,height=1)


def crop(w=320, h=90):
    im = Image.new("RGB",(w,h),"white")
    ImageDraw.Draw(im).text((20,20),"X = 1", fill="black")
    return im


def batch(images, *, complexities=(), warnings=()):
    crops = []
    targets = []
    for i,im in enumerate(images):
        targets.append(pr.Target(i+1,(10,20,40,60),"formula","unsupported_glyph"))
        info = CropInfo(targets[-1].bbox, complexity=complexities[i] if complexities else (),warnings=warnings)
        crops.append((im,info))
    with patch.object(pr,"inspect_crops",return_value=crops):
        return pr.prepare(b"",targets)


class AdaptiveTests(TestCase):
    def test_local_symbol_checks_do_not_treat_every_coefficient_as_typo(self):
        def check(native,tex):
            glyphs = [Glyph(c,10*i,10*i+10,30,18) for i,c in enumerate(native)]
            return check_formula(glyphs,tex)
        self.assertEqual(check("1og(1/4)",r"1 \log(1/4)")[0]["native"],"1og")
        self.assertEqual(check("c0s(x)",r"\cos(x)")[0]["native"],"c0s")
        self.assertFalse(check("1log(1/4)",r"1 \log(1/4)"))
        self.assertFalse(check("θϑ",r"\theta+\vartheta"))
        self.assertFalse(check("θθ",r"\vartheta+\vartheta"))
        self.assertEqual(check("θθ",r"\theta+\vartheta")[0]["reason"],"mixed_greek_forms")

    def test_exact_edges_and_areas(self):
        for size,limit in [((800,200),4),((801,100),2),((800,201),2),((1200,250),2),
                           ((1000,400),2),((1000,401),1),((1201,90),1),((100,800),4)]:
            self.assertEqual(pr.capacity(size),limit)
        self.assertEqual(pr.capacity((600,150),("linked_steps",)),1)

    def test_canvas_and_whitespace_can_downgrade(self):
        self.assertEqual(pr.plan_sizes([(792,150)]*4)[0].size,(1600,316))
        self.assertEqual([len(o.offsets) for o in pr.plan_sizes([(793,150)]*4)],[2,2])
        self.assertEqual([len(o.offsets) for o in pr.plan_sizes([(700,225)]*4)],[2,2])
        self.assertEqual([len(o.offsets) for o in pr.plan_sizes([(900,50),(50,900)])],[1,1])
        self.assertEqual(len(pr.plan_sizes([(700,100)]*4,limits=[4,1,4,4])),3)

    def test_complex_native_structures(self):
        self.assertIn("stacked_brackets",classify([char("\uf8e9")]))
        self.assertIn("stacked_brackets",classify([dict(char("\uf0fa"),fontname="ABCD+SymbolMT")]))
        self.assertNotIn("stacked_brackets",classify([dict(char("\uf0fa"),fontname="OtherFont")]))
        self.assertIn("multirow_equals",classify([char("="),char("=",20,100)]))
        self.assertIn("many_glyphs",classify([char("x",i*12) for i in range(36)]))
        self.assertFalse(classify([char("x",i*12) for i in range(35)]))
        self.assertIn("linked_steps",classify([],changes=("linked_steps",)))

    def test_fraction_needs_rows_and_distinct_bars(self):
        rows = [char("x",x,y) for x in (30,130) for y in (50,88)]
        self.assertFalse(classify(rows,[bar(20),bar(20)]))
        self.assertFalse(classify(rows[:-1],[bar(20),bar(120)]))
        self.assertIn("multiple_fractions",classify(rows,[bar(20),bar(120)]))

    def test_complexity_agrees_in_queue_and_prepared_batches(self):
        ims = [crop() for _ in range(5)]
        for i,im in enumerate(ims):
            im.putpixel((30+i,30),(255,0,0))
        flags = [(),(),("linked_steps",),(),()]
        sizes = {i:im.size for i,im in enumerate(ims)}
        limits = {i:pr.capacity(im.size,flags[i]) for i,im in enumerate(ims)}
        groups = pr.suggest_groups(sizes,limits=limits)
        self.assertEqual(sorted(len(ids) for ids,_ in groups),[1,4])
        for ids,layout in groups:
            got, = batch([ims[i] for i in ids],complexities=[flags[i] for i in ids])
            self.assertEqual(got.layout,layout.name)
            if 2 in ids:
                self.assertEqual(ids,[2])
        self.assertEqual(len(batch(ims[:2],complexities=[(),flags[2]])),2)

    def test_exact_duplicate_rejected_but_changed_mark_survives(self):
        im = crop()
        padded = ImageOps.expand(im,border=4,fill="white")
        with self.assertRaisesRegex(ValueError,"Repeated"):
            batch([im,padded])
        padded.putpixel((40,40),(0,0,0))
        self.assertEqual(len(batch([im,padded])),1)

    def test_hold_stops_before_network(self):
        groups = batch([crop()],warnings=("crossing_line",))
        with TemporaryDirectory() as d, patch("requests.Session") as session:
            with self.assertRaisesRegex(ReviewError,"Flagged"):
                submit(groups,confirm=pr.preview_id(groups),cache=Path(d))
            session.assert_not_called()

    def test_permission_failure_does_not_send_chat_or_log_credentials(self):
        groups = batch([crop()])
        config = dict(COZE_ENABLED="true",KBOT_PDF_COZE="on",COZE_PDF_TOKEN="dummy-only",
                      COZE_PDF_API_BASE="https://api.coze.com",COZE_PDF_BOT_ID="123")
        with TemporaryDirectory() as d, patch.dict(os.environ,config), patch("requests.Session") as session:
            post = session.return_value.__enter__.return_value.post
            response = post.return_value.__enter__.return_value
            response.status_code = 200
            response.json.return_value = {"code":4101,"msg":"dummy-only"}
            result, = submit(groups,confirm=pr.preview_id(groups),cache=Path(d))
            self.assertEqual(result["stage"],"upload")
            self.assertIn("4101",result["error"])
            self.assertNotIn("dummy-only",json.dumps(result))
            self.assertFalse(result["usage"])
            self.assertEqual(post.call_count,1)
            with self.assertRaises(ReviewError):
                submit(groups,confirm=pr.preview_id(groups),cache=Path(d))
            self.assertEqual(post.call_count,1)

    def test_latex_json_escaping(self):
        b, = batch([crop()])
        raw = r'{"items":[{"id":"A","status":"ok","value":"\\frac{x_{i}^{2}}{2}"}]}'
        self.assertEqual(validate_answer(raw,b)[0]["value"],r"\frac{x_{i}^{2}}{2}")
        with self.assertRaises(ValueError):
            validate_answer(raw.replace("\\\\","\\"),b)
