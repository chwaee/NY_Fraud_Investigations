from contextlib import redirect_stdout
from email.message import Message
from io import BytesIO, StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from zipfile import ZipFile

from nyfi import county as c, evidence as e, research_report as report, state_ledger, mcp
from nyfi import __main__ as cli
from nyfi.store import encode, put, save_capture

URL = c.OSC+"/local-government/audits/county/2020/01/02/invented-county-review"
PDF = c.OSC+"/files/local-government/audits/2020/pdf/invented-county.pdf"


def index_html():
    return (f'<div class="views-row"><div>County, Local Development Corporation | Purchasing</div>'
            f'<h3><a href="{URL}">Invented County – Purchasing</a></h3></div><a href="?page=1" rel="next">Next</a>')


def report_html():
    return (f'<meta property="og:url" content="{URL}"><meta property="og:title" content="Invented County – Purchasing">'
            '<article><div class="field--name-field-issued-date">Issued Date January 02, 2020</div>'
            '<div class="field--name-body">An invented audit describes the procurement process and missing '
            'supporting documents. Officials described plans to improve their procedures and retain records.</div></article>'
            f'<a href="{PDF}">Full report and response</a><footer>Footer-only supplier</footer>')


class Response(BytesIO):
    status=200
    def __init__(self,raw,content_type="text/html"):
        super().__init__(raw)
        self.headers=Message()
        self.headers["Content-Type"]=content_type


class CountyEvidence(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)

    def receipt(self,body,url):
        raw=body.encode() if isinstance(body,str) else body
        return dict(url=url,sha256=put(self.root,raw),size=len(raw),charset="utf-8")

    def documents(self,body="Invented Supplier lacked supporting records.\f\fManagement described corrective procedures.\f"):
        idx=self.receipt(index_html(),c.index_url("osc"))
        self.index=save_capture(self.root,"county",{"0":idx},revision=1,mode="index",source="osc",requested_pages=1)
        r=self.receipt(report_html(),URL)
        with patch.object(c,"fetch",return_value=r):
            self.library=c.capture(self.root,self.index,[URL])
        r=self.receipt(b"%PDF-invented-original",PDF)
        r.update(extracted=put(self.root,body.encode()),extracted_size=len(body.encode()),
                 extractor="synthetic",extraction_args=["-layout"])
        self.doc=save_capture(self.root,"county",{"0":r},revision=1,mode="documents",library=self.library)
        return r

    def claim(self):
        return e.create(self.root,dict(statement="Check whether supporting procurement records exist.",
                         entity="Invented County program",period=dict(start="2020-01-01",end="2020-12-31"),
                         questions=["Where is the published purchase-order register?"]))

    def add(self,cid,item=0,quote="Invented Supplier lacked supporting records.",**extra):
        record=dict(reference=dict(kind="county",capture=self.doc,item=item),quote=quote,stance="supports",
                    note="Draft assessment using invented source material.")
        record.update(extra)
        return e.append(self.root,cid,record)

    def test_index_keeps_entity_classes_and_partial_scope(self):
        self.documents()
        r=c.replay(self.root,self.index)[1]
        self.assertFalse(r["complete_archive"])
        self.assertTrue(r["more_available"])
        self.assertEqual(r["items"][0]["classes"],"County, Local Development Corporation")
        with patch.object(c,"fetch") as net:
            with self.assertRaises(ValueError):c.capture(self.root,self.index,[URL+"/unlisted"])
            net.assert_not_called()
        bad=self.receipt(index_html(),c.index_url("osc",1))
        first=self.receipt(index_html(),c.index_url("osc"))
        cid=save_capture(self.root,"county",{"0":first,"1":bad},revision=1,mode="index",source="osc")
        with self.assertRaises(ValueError):c.replay(self.root,cid)

    def test_restrict_hosts_filters_and_attachments(self):
        for url in [URL.replace("https:","http:"),URL+"?tracking=1",URL+"#x",
                    URL.replace("www.osc.ny.gov","www.osc.ny.gov.bad.invalid"),
                    c.OSC_INDEX,c.index_url("osc").replace("86%5D=86","86%5D=91"),
                    "https://www4.erie.gov/comptroller/sites/www4.erie.gov.comptroller/files/%2e%2e/secret.pdf"]:
            with self.assertRaises(ValueError):c.source_for(url)
        self.assertEqual(c.source_for(URL),("osc","report"))
        self.assertEqual(c.source_for(PDF),("osc","pdf"))

    def test_report_body_and_pdf_page_numbers(self):
        self.documents()
        item=c.replay(self.root,self.library)[1]["items"][0]
        self.assertNotIn("Footer-only",item["body"])
        self.assertEqual(item["published"],"2020-01-02")
        pages=c.replay(self.root,self.doc)[1]["items"]
        self.assertEqual([i["page"] for i in pages],[1,3])
        self.assertEqual({i["family"] for i in pages},{URL})
        with redirect_stdout(StringIO()):
            report.county_view(self.root,self.doc)
            report.county_search(self.root,self.doc,"supporting records")
        self.assertEqual(json.loads((self.root/"county"/self.doc/"search.json").read_bytes())["items"][0]["page"],1)

    def test_unrecognized_report_cannot_become_empty_data(self):
        self.documents()
        bad=self.receipt("<html>Service unavailable",URL)
        with patch.object(c,"fetch",return_value=bad):
            with self.assertRaises(ValueError):c.capture(self.root,self.index,[URL])
        bad=self.receipt(report_html().replace('content="'+URL+'"','content="'+URL+'-different"'),URL)
        with patch.object(c,"fetch",return_value=bad):
            with self.assertRaises(ValueError):c.capture(self.root,self.index,[URL])

    def test_retry_journal_and_no_retry_on_denial(self):
        headers=Message();headers["Retry-After"]="0"
        error=HTTPError(c.index_url("osc"),429,"Limited",headers,BytesIO(b"wait"))
        opener=Mock();opener.open.side_effect=[error,Response(index_html().encode())]
        with patch.object(c,"build_opener",return_value=opener),patch.object(c.time,"sleep") as sleep:
            receipt=c.fetch(self.root,c.index_url("osc"))
        self.assertEqual(opener.open.call_count,2)
        sleep.assert_called_once()
        self.assertEqual(len(list((self.root/"acquisitions").glob("*.json"))),2)
        c.verify_attempt(self.root,receipt["acquisition"])
        denied=HTTPError(c.index_url("osc"),403,"Denied",Message(),BytesIO(b"denied"))
        opener.open.reset_mock();opener.open.side_effect=denied
        with patch.object(c,"build_opener",return_value=opener),patch.object(c.time,"sleep") as sleep:
            with self.assertRaises(HTTPError):c.fetch(self.root,c.index_url("osc"))
        self.assertEqual(opener.open.call_count,1)
        sleep.assert_not_called()

    def test_held_pdf_error_page_is_retained(self):
        opener=Mock();opener.open.return_value=Response(b"<html>Error</html>")
        with patch.object(c,"build_opener",return_value=opener):
            with self.assertRaises(ValueError):c.fetch(self.root,PDF)
        logs=list((self.root/"acquisitions").glob("*.json"))
        self.assertEqual(len(logs),1)
        event=json.loads(logs[0].read_bytes())
        self.assertEqual(event["outcome"],"held")
        self.assertEqual((self.root/"objects"/event["receipt"]["sha256"]).read_bytes(),b"<html>Error</html>")

    def test_citation_quotation_and_schema(self):
        self.documents();cid=self.claim()
        for ref in [dict(kind="county",capture=self.doc,item=True),
                    dict(kind="county",capture=self.index,item=0),
                    dict(kind="file",capture=self.doc,item=0)]:
            with self.assertRaises(ValueError):e.resolve(self.root,ref)
        with self.assertRaises(ValueError):self.add(cid,quote="An invented unsupported assertion.")
        self.assertEqual(e.history(self.root,cid),[])
        eid=self.add(cid)
        with self.assertRaises(ValueError):self.add(cid)
        data=e.replay(self.root,cid)[1]
        self.assertEqual(data["items"][0]["id"],eid)
        self.assertEqual(data["items"][0]["citation"]["locator"]["pdf_page"],1)
        self.assertEqual(data["items"][0]["authorship"],"agent_draft")
        self.assertEqual(data["review_gaps"]["human_review"],1)

    def test_corrections_preserve_original_and_count_shared_family_once(self):
        self.documents();cid=self.claim();eid=self.add(cid)
        self.add(cid,item=1,quote="Management described corrective procedures.",stance="context")
        e.append(self.root,cid,dict(note="A human now records a conflicting interpretation.",stance="contradicts",
                 authorship="human",assessments={"independence":dict(status="shared_origin",reason="Same audit PDF.")}),eid)
        events=e.history(self.root,cid)
        self.assertEqual(events[0]["stance"],"supports")
        result=e.replay(self.root,cid)[1]
        self.assertEqual(result["stances"],{"contradicts":1,"context":1})
        self.assertEqual(result["distinct_originals"],1)
        self.assertEqual(result["source_families"],1)
        self.assertEqual(result["publishers"],1)
        self.assertEqual(result["items"][0]["authorship"],"human")
        with self.assertRaises(ValueError):
            e.append(self.root,cid,dict(note="Unsupported confidence label",assessments={"identity":dict(status="certain",reason="x")}),eid)

    def test_checkpoint_detects_tail_removal_and_allows_append(self):
        self.documents();cid=self.claim();eid=self.add(cid)
        seal=e.checkpoint(self.root,cid)
        e.append(self.root,cid,dict(note="New review after checkpoint."),eid)
        self.assertEqual(e.verify_checkpoint(self.root,seal),cid)
        files=sorted((self.root/"claims"/cid/"events").glob("*.json"))
        files[-1].unlink()
        self.assertEqual(e.verify_checkpoint(self.root,seal),cid)
        files[0].unlink()
        with self.assertRaises(OSError):e.verify_checkpoint(self.root,seal)

    def test_mirrors_do_not_add_an_independent_source_group(self):
        items=[dict(citation=dict(family="original-page",object="same-bytes")),
               dict(citation=dict(family="mirror-page",object="same-bytes")),
               dict(citation=dict(family="mirror-page",object="attached-response"))]
        self.assertEqual(e.source_groups(items),1)

    def test_byte_changes_and_event_changes_fail_verification(self):
        receipt=self.documents();cid=self.claim();self.add(cid)
        file=next((self.root/"claims"/cid/"events").glob("*.json"))
        raw=file.read_bytes()
        file.write_bytes(raw.replace(b"Draft assessment",b"False assessment"))
        with self.assertRaises(ValueError):e.history(self.root,cid)
        file.write_bytes(raw)
        (self.root/"objects"/receipt["extracted"]).write_bytes(b"changed")
        with self.assertRaises(ValueError):e.history(self.root,cid)

    def test_agent_read_only_opt_in_and_private_reason_exclusion(self):
        self.documents();cid=self.claim();eid=self.add(cid)
        e.append(self.root,cid,dict(note="Private review detail.",assessments={
            "identity":dict(status="candidate",reason="Private assessment reason.")}),eid)
        tools=mcp.TOOLS|mcp.RESEARCH_TOOLS
        before={p:p.stat().st_mtime_ns for p in self.root.rglob("*")}
        with self.assertRaises(ValueError):mcp.execute(self.root,"nyfi_claim_evidence",dict(claim=cid))
        result=mcp.execute(self.root,"nyfi_claim_evidence",dict(claim=cid),tools)
        self.assertNotIn("Private review detail",str(result))
        self.assertNotIn("Private assessment reason",str(result))
        query=mcp.execute(self.root,"nyfi_county_search",dict(capture=self.doc,text="supporting records"),tools)
        self.assertEqual(query["items"][0]["page"],1)
        self.assertEqual(before,{p:p.stat().st_mtime_ns for p in self.root.rglob("*")})

    def test_cross_reference_is_literal_and_keeps_page_hash(self):
        self.documents()
        fake=dict(mode="selected",items=[dict(contract=dict(payee="Invented Supplier",contract="0"*25),
                  detail=dict(fields={"Vendor Name":"Invented Supplier","Contract Number":"C001111"}),
                  status="review")])
        with patch.object(c.state_checks,"replay",return_value=(None,fake)):
            cid=c.crossref(self.root,self.doc,["a"*16])
            data=c.replay(self.root,cid)[1]
        hit=data["items"][0]["mentions"][0]
        self.assertEqual(hit["page"],1)
        self.assertEqual(hit["source_sha"],c.replay(self.root,self.doc)[1]["items"][0]["source_sha"])
        self.assertEqual(len(data["items"][0]["mentions"]),1)

    def test_payment_citation_keeps_original_line_and_signed_amount(self):
        name=state_ledger.fiscal_name(2020)
        header=["Report Parameters","Number of records: 1","test",
                "Payments made during: "+name[:-4],"test","",
                "\t".join('"'+v+'"' for v in state_ledger.HEADER)]
        row=["fake","Invented Supplier","04/01/2020","Invented Unit","TestVoucher","-1.25","Test","0"*25]
        archive=self.root/"test.zip"
        with ZipFile(archive,"w") as z:
            z.writestr(name,"\n".join(header+["\t".join('"'+v+'"' for v in row)])+"\n")
        lid=state_ledger.acquire(self.root,2020,archive)
        body,citation=e.resolve(self.root,dict(kind="payment",capture=lid,line=8))
        self.assertEqual(json.loads(body)["cents"],-125)
        self.assertEqual(citation["locator"]["zip_line"],8)
        self.assertEqual(citation["contract"],"0"*25)
        with self.assertRaises(ValueError):e.resolve(self.root,dict(kind="payment",capture=lid,line=9))

    def test_reports_and_cli_verification(self):
        self.documents();cid=self.claim();self.add(cid)
        with redirect_stdout(StringIO()),patch.object(cli,"ROOT",self.root):
            cli.main(["claim-report",cid])
            cli.main(["county-replay",self.doc])
            cli.main(["verify"])
            with self.assertRaises(ValueError):cli.main(["--demo","county-index"])
        html=(self.root/"claims"/cid/"review.html").read_text()
        self.assertIn("Evidence and acquisition",html)
        self.assertIn("Agent draft",html)
        self.assertIn("program",json.loads((self.root/"claims"/cid/"results.json").read_bytes())["entity"])
