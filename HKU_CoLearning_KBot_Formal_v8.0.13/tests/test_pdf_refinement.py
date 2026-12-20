"""Offline tests of formula bounds, duplicate safety and local OCR reuse."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw, ImageOps

from knowledge_service.pdf_crop import refine, snap_edges
from knowledge_service.pdf_image_filter import ImageIndex, uniform, image_inventory
from knowledge_service.pdf_ocr import PdfOcr, Line
from knowledge_service.pdf_review import Target, prepare


def glyph(s,x,y=80,font="CambriaMath"):
    return dict(text=s,x0=x,x1=x+10,top=y,bottom=y+20,size=20,fontname=font)


def shape(x,y,w,h):
    return dict(x0=x,top=y,x1=x+w,bottom=y+h,width=w,height=h,linewidth=3)


def page(chars,lines=()):
    return SimpleNamespace(chars=chars,lines=list(lines),rects=[],curves=[],cropbox=(0,0,600,500))


class Bounds(TestCase):
    def test_neighbouring_letter_but_not_end_of_prose(self):
        seed = (120,80,150,100)
        old = (111,71,159,109)
        core = [glyph(s,120+10*i) for i,s in enumerate("x=y")]
        letter = glyph("F",102,font="Arial")
        got = refine(page([letter]+core),seed,old)
        self.assertLess(got.bbox[0],102)
        other = refine(page([glyph("O",92.05,font="Arial"),letter]+core),seed,old)
        self.assertEqual(other.bbox,old)

    def test_join_needs_aligned_equal_sign(self):
        left = [glyph(s,100+10*i) for i,s in enumerate("a=b")]
        for first,join in [("=",True),("x",False)]:
            right = [glyph(s,150+10*i) for i,s in enumerate(first+"b=1")]
            got = refine(page(left+[glyph("θ",132,font="Arial")]+right),
                         (100,80,130,100),(91,71,139,109))
            self.assertEqual("linked_steps" in got.changes,join)

    def test_missing_fraction_requires_both_rows(self):
        main = [glyph(s,150+10*i) for i,s in enumerate("=xy")]
        def crop(rows):
            return refine(page(main+rows,[shape(85,90,60,1)]),(150,80,180,100),(141,71,189,109))
        self.assertIn("adjacent_fraction",crop([glyph("x",98,66),glyph("y",100,94)]).changes)
        self.assertNotIn("adjacent_fraction",crop([glyph("x",98,66)]).changes)

    def test_diagonal_is_a_review_flag(self):
        got=refine(page([glyph(s,120+10*i) for i,s in enumerate("x=y")],[shape(123,60,19,80)]),
                   (120,80,150,100),(111,71,159,109))
        self.assertIn("crossing_line",got.warnings)

    def test_clip_to_visible_page(self):
        got=refine(page([glyph("L",0,font="Arial"),glyph("x",15),glyph("=",25),glyph("y",35)]),
                   (15,80,45,100),(6,71,54,109))
        self.assertEqual(got.bbox[0],0)

    def test_cut_ink_expands_but_removes_separate_next_row(self):
        im=Image.new("RGB",(120,120),"white")
        im.paste("black",(14,40,82,66))
        im.paste("black",(30,79,80,94))
        rect,flags=snap_edges(im,(20,20,95,82),(30,36,85,68),14)
        self.assertLess(rect[0],14)
        self.assertTrue(68<=rect[3]<79)
        self.assertFalse(flags)

    def test_manual_coordinates_remain_authoritative(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, NameObject
        import io
        doc=PdfWriter()
        p=doc.add_blank_page(width=300,height=200)
        stream=DecodedStreamObject()
        stream.set_data(b"0 g 10 169 40 8 re f")
        p[NameObject("/Contents")]=doc._add_object(stream)
        buf=io.BytesIO()
        doc.write(buf)
        t=Target(1,(15,15,45,40),"formula")
        with patch("knowledge_service.pdf_review.refine",side_effect=AssertionError):
            self.assertEqual(prepare(buf.getvalue(),[t]),prepare(buf.getvalue(),[t],smart=False))


class Filters(TestCase):
    def test_trim_only_white_and_match_kind(self):
        im=Image.new("RGB",(120,70),"white")
        im.paste("black",(30,20,92,40))
        index=ImageIndex()
        index.add("1","formula",im,trim_white=True)
        padded=ImageOps.expand(im,4,"white")
        self.assertEqual(index.add("2","formula",padded,trim_white=True)[0],"1")
        self.assertIsNone(index.add("3","unit",im,trim_white=True)[0])

    def test_minus_decimal_scripts_and_color_are_distinct(self):
        im=Image.new("RGB",(300,90),"white")
        draw=ImageDraw.Draw(im)
        draw.text((50,35),"x = 12 + y",fill="black")
        index=ImageIndex()
        index.add("ref","formula",im,trim_white=True)
        for i,(x,y,w,color) in enumerate([(69,40,6,"black"),(81,44,2,"black"),
                                          (58,28,3,"black"),(58,50,3,"black"),(58,50,3,"red")]):
            varied=im.copy()
            varied.paste(color,(x,y,x+w,y+2))
            alias,near=index.add(str(i),"formula",varied,trim_white=True)
            self.assertIsNone(alias)
        self.assertIsNotNone(near)

    def test_blank_only_not_sparse_marks(self):
        im=Image.new("RGB",(200,100),"white")
        self.assertTrue(uniform(im))
        im.putpixel((120,55),(252,252,252))
        self.assertFalse(uniform(im))

    def test_document_cache_preserves_per_page_coordinates_and_native_check(self):
        raster=Image.new("RGB",(500,500),"white")
        raster.paste("black",(45,55,70,87))
        raster.paste("black",(295,55,320,87))
        p=SimpleNamespace(width=500,height=500,cropbox=(0,0,500,500),page_number=1,
            images=[shape(0,0,220,200)],to_image=lambda **kw:SimpleNamespace(original=raster))
        ocr=PdfOcr(None,False)
        ocr.recognize=Mock(return_value=[Line((15,25,110,55),"Spectrum density",.99)])
        self.assertEqual(ocr.regions(p,"Spectrum density"),[])
        p.images=[shape(250,0,220,200)]
        region,=ocr.regions(p,"")
        self.assertEqual(region.bbox,(265,25,360,55))
        self.assertEqual(ocr.recognize.call_count,1)
        raster.putpixel((357,54),(0,0,0))
        ocr.regions(p,"")
        self.assertEqual(ocr.recognize.call_count,2)
        p.images=[shape(0,280,220,200)]
        self.assertEqual(ocr.regions(p,""),[])
        self.assertEqual(ocr.recognize.call_count,2)

    def test_recurring_margin_requires_identical_render_on_three_pages(self):
        stamp=shape(10,5,60,40)
        stamp["stream"]=SimpleNamespace(objid=3)
        pages=[]
        for i in range(4):
            raster=Image.new("RGB",(500,500),"white")
            raster.paste("black",(15,10,40,30))
            if i==3:
                raster.putpixel((55,20),(2,3,4))
            pages.append(SimpleNamespace(page_number=i+1,width=500,height=500,cropbox=(0,0,500,500),
                 images=[stamp],chars=[],to_image=lambda r=raster,**kw:SimpleNamespace(original=r),close=Mock()))
        with patch("pdfplumber.open") as opened:
            opened.return_value.__enter__.return_value.pages=pages
            rows=image_inventory(b"pdf")["images"]
        self.assertEqual([r["route"] for r in rows],["hold","reuse","reuse","inspect"])
        self.assertEqual(rows[2]["alias"],"1.1")
        self.assertEqual(rows[0]["occurrences"],3)
