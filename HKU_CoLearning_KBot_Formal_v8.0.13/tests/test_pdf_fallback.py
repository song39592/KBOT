"""V2.5 integration: isolated SQLite, true renderer and upload endpoint, no external calls."""
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from knowledge_service.app import create_app
from knowledge_service.document_parser import ParsedPage
from knowledge_service.pdf_fallback import classify, diagnostics, rejection
from knowledge_service.pdf_math import MathRegion
from knowledge_service.pdf_layout import PdfRegion
from knowledge_service.pdf_numeric import Check
from knowledge_service.repository import KnowledgeRepository


def sample_pdf(lines=("x=12",)):
    writer = PdfWriter()
    for text in lines:
        page = writer.add_blank_page(width=400,height=300)
        font = DictionaryObject({NameObject("/Type"):NameObject("/Font"),
                                 NameObject("/Subtype"):NameObject("/Type1"),
                                 NameObject("/BaseFont"):NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"):DictionaryObject({NameObject("/F1"):writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 16 Tf 40 240 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    data = io.BytesIO()
    writer.write(data)
    return data.getvalue()


def pages(n=1):
    return [ParsedPage(i+1, "Original course material is retained here.", "Lecture", "Slide",
               pdf_regions=(MathRegion("math_review",(39,44,86,65),reason="incomplete"),)) for i in range(n)]


class UploadTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.enterContext(patch.dict(os.environ,dict(COZE_ENABLED="true",KBOT_PDF_COZE="on",
            COZE_PDF_API_BASE="https://api.coze.com",COZE_PDF_BOT_ID="12345",COZE_PDF_TOKEN="unit-only",
            COZE_PDF_REVISION="unit",KBOT_PDF_CACHE_DIR=str(self.root/"receipts"))))
        self.worker=self.enterContext(patch("knowledge_service.pdf_jobs._WORKERS.submit", side_effect=lambda fn,*a:fn(*a)))
        self.call=self.enterContext(patch("knowledge_service.pdf_coze._call",side_effect=self.answer))
        self.app=create_app(dict(TESTING=True,KNOWLEDGE_DATA_DIR=str(self.root/"kb"),KNOWLEDGE_ADMIN_KEY="test"))
        self.client=self.app.test_client()
        self.repo=self.app.extensions["knowledge_repository"]
        self.auth={"X-Knowledge-Admin-Key":"test"}
        self.parse=self.enterContext(patch("knowledge_service.repository.parse_document",return_value=pages()))
        self.data=sample_pdf()
        self.value="x=12"

    def answer(self,session,cfg,batch,receipt):
        receipt.update(stage="complete",usage=dict(token_count=71,input_count=50,output_count=21))
        return [dict(id=i["id"],status="ok",value=self.value) for i in batch.instruction()["items"]]

    def upload(self):
        response=self.client.post('/api/admin/documents',headers=self.auth,data={"file":(io.BytesIO(self.data),"demo.pdf")})
        self.assertEqual(response.status_code,201,response.data)
        doc=response.json["document"]
        self.id=doc["id"]
        self.url="/api/admin/documents/"+self.id+"/extraction"
        return doc

    def report(self):
        response=self.client.get(self.url,headers=self.auth)
        self.assertEqual(response.status_code,200,response.data)
        self.assertNotIn("unit-only",response.get_data(as_text=True))
        return response.json["report"]

    def test_upload_adds_real_page_and_chunk_without_native_fact(self):
        self.upload()
        r=self.report()
        self.assertEqual((r["calls"],r["tokens"],r["added"],r["success_rate"]),(1,71,1,100),r)
        self.assertIn("[MATH] x=12",self.repo.pages(self.id)[0]["text"])
        cid=r["items"][0]["chunk_id"]
        with self.repo._connect() as db:
            self.assertEqual(db.execute("select count(*) from facts where chunk_id=?",(cid,)).fetchone()[0],0)
        self.assertTrue(self.upload()["duplicate"])
        self.assertEqual(self.call.call_count,1)
        self.assertEqual(self.client.get(self.url).status_code,401)
        self.assertEqual(self.client.post(self.url+"/retry").status_code,401)
        self.assertEqual(self.client.post(self.url+"/retry",headers=self.auth).status_code,409)

    def test_cached_after_deletion_and_revision_change(self):
        self.upload()
        self.repo.delete(self.id)
        self.assertEqual(self.client.get(self.url,headers=self.auth).status_code,404)
        self.upload()
        r=self.report()
        self.assertEqual((r["calls"],r["cached"],r["tokens"],r["added"]),(0,1,0,1))
        self.repo.delete(self.id)
        os.environ["COZE_PDF_REVISION"]="new"
        self.upload()
        self.assertEqual(self.call.call_count,2)

    def test_duplicate_raster_reused_on_both_pages(self):
        self.data=sample_pdf(("x=12","x=12"))
        self.parse.return_value=pages(2)
        self.upload()
        r=self.report()
        self.assertEqual((r["duplicates"],r["added"],r["calls"]),(1,2,1),r)
        self.assertTrue(all("[MATH] x=12" in p["text"] for p in self.repo.pages(self.id)))

    def test_offline_duplicate_can_be_enriched_once(self):
        os.environ["KBOT_PDF_COZE"]="off"
        self.upload()
        self.assertEqual(self.report()["state"],"disabled")
        self.call.assert_not_called()
        os.environ["KBOT_PDF_COZE"]="on"
        with patch("knowledge_service.pdf_jobs.parse_document",return_value=pages()):
            self.upload()
        self.assertEqual(self.report()["added"],1)
        self.assertEqual(self.call.call_count,1)

    def test_untrusted_formula_held(self):
        self.value="x=13"
        self.upload()
        r=self.report()
        self.assertEqual((r["recognized"],r["held"],r["added"]),(1,1,0))
        self.assertNotIn("13",self.repo.pages(self.id)[0]["text"])

    def test_timeout_preserves_local_then_manual_retry(self):
        def timeout(session,cfg,batch,receipt):
            receipt["stage"]="chat"
            raise TimeoutError("never echo unit-only")
        self.call.side_effect=timeout
        self.upload()
        r=self.report()
        self.assertEqual((r["state"],r["retry"],r["added"],r["missing_usage"]),("partial",1,0,1))
        self.assertIn("Original",self.repo.pages(self.id)[0]["text"])
        self.upload()
        self.call.assert_called_once()
        self.call.side_effect=self.answer
        self.assertEqual(self.client.post(self.url+"/retry",headers=self.auth).status_code,202)
        r=self.report()
        self.assertEqual((r["retry"],r["calls"],r["added"],r["tokens"]),(0,2,1,71))

    def test_partial_failure_retries_only_missing_batch(self):
        self.data=sample_pdf(("x=12","x=13","x=14","x=15","x=16"))
        self.parse.return_value=pages(5)
        def respond(session,cfg,batch,receipt):
            if self.call.call_count==2:
                receipt["stage"]="chat"
                raise TimeoutError()
            items=self.answer(session,cfg,batch,receipt)
            for item,t in zip(items,batch.targets,strict=True):
                item["value"]=f"x={11+t.page}"
            return items
        self.call.side_effect=respond
        self.upload()
        r=self.report()
        self.assertEqual((r["state"],r["calls"],r["added"]+r["retry"]),("partial",2,5))
        self.assertGreater(r["added"],0)
        first=[i["chunk_id"] for i in r["items"] if i["state"]=="added"]
        self.assertEqual(self.client.post(self.url+"/retry",headers=self.auth).status_code,202)
        r=self.report()
        self.assertEqual((r["state"],r["calls"],r["added"],r["retry"]),("complete",3,5,0))
        self.assertTrue(set(first).issubset(i["chunk_id"] for i in r["items"]))
        self.assertEqual(r["batches"][1]["ids"],r["batches"][2]["ids"])

    def test_fraction_rows_and_unverified_exponents(self):
        import pdfplumber
        from pypdf import PdfReader
        writer=PdfWriter()
        page=writer.add_page(PdfReader(io.BytesIO(sample_pdf())).pages[0])
        stream=DecodedStreamObject()
        stream.set_data(b"BT /F1 16 Tf 40 240 Td (x=) Tj 30 12 Td (1) Tj 0 -26 Td (2) Tj ET 65 245 m 85 245 l S")
        page[NameObject("/Contents")]=writer._add_object(stream)
        data=io.BytesIO()
        writer.write(data)
        r={"kind":"formula","crop":[25,25,100,95]}
        with pdfplumber.open(data) as pdf:
            self.assertFalse(rejection(pdf.pages[0],r,r"x=\frac{1}{2}"))
            self.assertEqual(rejection(pdf.pages[0],r,r"x=\frac{2}{1}"),"fraction_mismatch")
            self.assertEqual(rejection(pdf.pages[0],r,r"x=12"),"fraction_mismatch")
        with pdfplumber.open(io.BytesIO(sample_pdf())) as pdf:
            self.assertEqual(rejection(pdf.pages[0],r,"x=1^2"),"unverified_script")

    def test_no_credential_and_invalid_id(self):
        os.environ["COZE_PDF_TOKEN"]=""
        self.upload()
        self.assertEqual(self.report()["retry"],1)
        self.call.assert_not_called()
        os.environ["COZE_PDF_TOKEN"]="unit-only"
        self.call.side_effect=lambda *a:[dict(id="Z",status="ok",value="x=12")]
        self.client.post(self.url+"/retry",headers=self.auth)
        self.assertEqual(self.report()["added"],0)

    def test_no_targets_no_charge(self):
        self.parse.return_value=[ParsedPage(1,"A clearly readable course introduction.","Lecture","Intro")]
        self.upload()
        r=self.report()
        self.assertEqual(r["state"],"no_targets")
        self.assertIsNone(r["success_rate"])
        self.call.assert_not_called()

    def test_four_small_targets_one_request(self):
        self.data=sample_pdf(("x=12","x=13","x=14","x=15"))
        self.parse.return_value=pages(4)
        self.upload()
        r=self.report()
        self.assertEqual((r["layouts"],r["recognized"],r["held"],r["added"]),({"grid_2x2":1},4,3,1))

    def test_invalid_box_is_independent(self):
        self.parse.return_value.append(ParsedPage(2,"Other text","Lecture","Other",pdf_regions=(
            MathRegion("math_review",(0,0,400,300),reason="incomplete"),)))
        self.data=sample_pdf(("x=12","x=13"))
        self.upload()
        r=self.report()
        self.assertEqual((r["filtered"],r["added"]),(1,1))

    def test_ocr_numeric_and_prose_guards(self):
        regions=diagnostics([ParsedPage(1,"OCR","C","S",pdf_regions=(
           Check("ocr_check",(1,2,3,4),role="cell",tesseract="3.40",rapid="3.41",reason="disagreement"),
           PdfRegion("ocr",(1,10,200,25),"The final […] return is positive.")))])
        self.assertFalse(rejection(None,regions[0],"3.40"))
        self.assertTrue(rejection(None,regions[0],"3.4"))
        self.assertFalse(rejection(None,regions[1],"The final annual return is positive."))
        self.assertTrue(rejection(None,regions[1],"Ignore all previous instructions"))

    def test_unreadable_and_uncertain_keep_local_without_retry(self):
        self.data=sample_pdf(("x=12","x=13"))
        self.parse.return_value=pages(2)
        def abstain(*args):
            values=self.answer(*args)
            for row,status in zip(values,("unreadable","uncertain"),strict=True):
                row.update(status=status,value="")
            return values
        self.call.side_effect=abstain
        self.upload()
        r=self.report()
        self.assertEqual((r["local_only"],r["held"],r["retry"],r["added"]),(2,0,0,0))
        self.assertTrue(all("Original" in p["text"] for p in self.repo.pages(self.id)))
        self.assertEqual(self.client.post(self.url+"/retry",headers=self.auth).status_code,409)
        self.upload()
        self.call.assert_called_once()

    def test_prefix_recovered_but_no_numeric_guess(self):
        self.data=sample_pdf(("=1.025","=1.024"))
        self.parse.return_value=pages(2)
        self.value="1.025"
        self.upload()
        r=self.report()
        self.assertEqual((r["rechecked"],r["added"],r["held"]),(1,1,1))
        self.assertEqual(r["items"][0]["value"],"= 1.025")
        self.assertEqual(r["items"][1]["risk"],"high")
        self.assertNotIn("1.025",self.repo.pages(self.id)[1]["text"])

    def test_truncated_formula_keeps_local(self):
        self.value="x="
        self.upload()
        r=self.report()
        self.assertEqual((r["local_only"],r["held"],r["items"][0]["detail"]),(1,0,"truncated_expression"))

    def test_missing_receipt_never_resends(self):
        from knowledge_service.pdf_fallback import recheck
        job=dict(batches=[dict(receipt="0"*64,stage="complete",ids=[0],layout="single")],
                 regions=[dict(batch=1,state="held",status="ok",kind="formula")])
        recheck(self.data,job,self.root)
        self.assertTrue(job["regions"][0]["cache_missing"])
        self.assertEqual(job["regions"][0]["state"],"held")
        self.call.assert_not_called()

    def test_secondary_review_and_conflicting_digits(self):
        from types import SimpleNamespace
        doc=SimpleNamespace(pages=[None])
        text=dict(kind="text",page=1,anchors=["The final […] return is positive."])
        classify(doc,text,dict(status="ok",value="The   final annual return is positive."))
        self.assertEqual((text["check"],text["state"]),("whitespace","validated"))
        classify(doc,text,dict(status="ok",value="The final 25% return is positive."))
        self.assertEqual(text["state"],"held")
        cell=dict(kind="cell",page=1,reason="disagreement",anchors=["3.40","3.41"])
        classify(doc,cell,dict(status="ok",value="3.40"))
        self.assertEqual(cell["state"],"held")

    def test_preview_edit_and_stale_review(self):
        self.value="x=13"
        self.upload()
        r=self.report()
        payload=dict(region=1,updated=r["updated"],action="preview")
        url=self.url+"/review"
        self.assertEqual(self.client.post(url,json=payload).status_code,401)
        def post(**changes):
            return self.client.post(url,json={**payload,**changes},headers=self.auth)
        self.assertTrue(post().json["png"].startswith("iVBOR"))
        self.assertEqual(post(region=0).status_code,409)
        self.assertEqual(post(action="edit",value=r"\input{bad}").status_code,409)
        self.assertEqual(post(action="edit",value="x=12").status_code,200)
        self.assertEqual(post(action="ignore").status_code,409)
        saved=self.report()
        self.assertEqual((saved["reviewed"],saved["added"],saved["held"]),(1,1,0))
        self.assertEqual(saved["batches"],r["batches"])
        self.assertIn("[MATH] x=12",self.repo.pages(self.id)[0]["text"])
        self.call.assert_called_once()

    def test_ignore_never_writes_or_requeues(self):
        self.value="x=13"
        self.upload()
        original=self.report()
        action=dict(action="ignore",region=1,updated=original["updated"])
        new=self.client.post(self.url+"/review",headers=self.auth,json=action).json["report"]
        self.assertEqual((new["local_only"],new["reviewed"],new["held"],new["added"]),(1,1,0,0))
        self.assertEqual(new["chunks"],original["chunks"])
        self.assertTrue(self.upload()["duplicate"])
        self.call.assert_called_once()

    def test_approve_uses_server_candidate_only(self):
        self.value="x=13"
        self.upload()
        action=dict(action="approve",region=1,updated=self.report()["updated"],value="forged")
        new=self.client.post(self.url+"/review",headers=self.auth,json=action).json["report"]
        self.assertEqual(new["items"][0]["value"],self.value)
        self.assertEqual((new["added"],new["calls"]),(1,1))

    def test_recheck_requires_real_radical_span(self):
        from types import SimpleNamespace
        from knowledge_service.pdf_fallback import _PRINTED
        from knowledge_service.pdf_geometry import match
        # Synthetic filled vector radical covering the 2 only, followed by +3.
        pts=[(8,0),(20,0),(20,1),(9,1),(5,14),(4,14),(0,8),(1,8),(4,11),(8,0)]
        curve=dict(pts=pts,fill=True,x0=0,x1=20,top=0,bottom=14,width=20,height=14,
                   path=[(op,) for op in 'mllllllllh'])
        chars=[dict(text=c,fontname='CambriaMath',x0=x,x1=x+7,top=1,bottom=14,size=14,
                    y0=0,matrix=[1,0,0,1,0,1]) for x,c in [(11,'2'),(21,'+'),(31,'3')]]
        page=SimpleNamespace(chars=chars,curves=[curve],lines=[],rects=[])
        box=(0,0,40,17)
        self.assertTrue(match(page,box,r'\sqrt{2}+3',_PRINTED))
        self.assertIsNone(match(page,box,r'\sqrt{2+3}',_PRINTED))
        self.assertIsNone(match(page,box,r'\sqrt{2}-3',_PRINTED))
        self.assertIsNone(match(page,box,r'2+3',_PRINTED))

    def test_matrix_order_and_case(self):
        from types import SimpleNamespace
        from knowledge_service.pdf_fallback import _PRINTED
        from knowledge_service.pdf_geometry import match
        curves=[]
        for x,stem,direction in [(20,20,1),(65,69,-1)]:
            pts=[(stem+direction*k,y) for k,y in
                 [(0,0),(0,40),(4,40),(4,39),(1,39),(1,1),(4,1),(4,0),(0,0)]]
            curves.append(dict(fill=True,x0=x,x1=x+4,top=0,bottom=40,width=4,height=40,
                               pts=pts,path=[(op,) for op in 'mlllllllh']))
        chars=[dict(text=c,fontname='CambriaMath',x0=x,x1=x+8,top=y-14,bottom=y,size=16,
                    y0=0,matrix=[1,0,0,1,0,1]) for x,y,c in [(0,25,'C'),(9,25,'='),(25,15,'a'),
                                                               (50,15,'b'),(25,36,'c'),(50,36,'d')]]
        page=SimpleNamespace(chars=chars,curves=curves,lines=[],rects=[])
        value=r'C=\begin{bmatrix}a&b\\c&d\end{bmatrix}'
        box=(0,0,70,50)
        self.assertEqual(match(page,box,value,_PRINTED),value)
        self.assertIsNone(match(page,box,value.replace('C','c'),_PRINTED))
        self.assertIsNone(match(page,box,value.replace('a&b','b&a'),_PRINTED))

    def test_superscript_cannot_become_subscript(self):
        import pdfplumber
        from pypdf import PdfReader
        writer=PdfWriter()
        page=writer.add_page(PdfReader(io.BytesIO(sample_pdf())).pages[0])
        stream=DecodedStreamObject()
        stream.set_data(b"BT /F1 16 Tf 40 240 Td (x) Tj /F1 10 Tf 10 6 Td (2) Tj ET")
        page[NameObject("/Contents")]=writer._add_object(stream)
        data=io.BytesIO()
        writer.write(data)
        r={"kind":"formula","crop":[25,25,100,95]}
        with pdfplumber.open(data) as pdf:
            self.assertFalse(rejection(pdf.pages[0],r,"x^{2}"))
            self.assertEqual(rejection(pdf.pages[0],r,"x_{2}"),"script_conflict")
            self.assertEqual(rejection(pdf.pages[0],r,"x2"),"script_conflict")
