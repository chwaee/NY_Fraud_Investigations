from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from nyfi import __main__ as cli, mcp, oversight as o, oversight_sources as s, oversight_report as report
from nyfi import state_checks, state_ledger as ledger
from nyfi.store import atomic, encode, put, save_capture

OGS_HEADERS = ["Contractor Name & Address", "FEIN #", "Agency/Authority Name",
               "Agency/Authority Contact Email & Phone Number", "Date of Non-Responsibility Determination"]
DOL_HEADERS = ["Agency", "Fiscal Officer", "FEIN", "Employer Name", "Employer DBA Name", "Address",
               "Debarment Start Date", "Debarment End Date"]
NAME = "Imaginary Field, Inc."
URL = "https://www.osc.ny.gov/state-agencies/audits/2020/01/01/invented-review"


def table(headers, rows):
    return "<table><tr>" + "".join("<th>"+h+"</th>" for h in headers) + "</tr>" + "".join(
        "<tr>"+"".join("<td>"+c+"</td>" for c in row)+"</tr>" for row in rows)+"</table>"


def dol(first=1, end=1, total=1, rows=None):
    rows = rows if rows is not None else [
        ["DOL", "DOL", "masked", NAME, "", "invented street", "04/02/2020", "04/03/2020"]]
    return ('<h1>NYSDOL Debarments</h1><span>'+f"{total} items found, displaying {first} to {end}.</span>" +
            table(DOL_HEADERS, rows))


def audit(url=URL):
    return (f'<meta property="og:title" content="Invented audit"><meta property="og:url" content="{url}">'
            '<article><div class="field--name-field-issued-date">Issued Date January 01, 2020</div>'
            '<div class="field--name-field-ctsga-agency-authority">Agency/Authority Imaginary Agency</div>'
            '<div class="field--name-body"><h2>Findings</h2><p>The invented agency kept supporting records. '
            'A separate sample of invoices had missing dates. Officials corrected the issue in a follow-up.</p>'
            '<p>Report 2020-S-1</p></div></article>'
            '<footer>FOOTER ONLY SUBJECT</footer>')


class OversightTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def receipt(self, body, url, form=None):
        raw = body.encode()
        return dict(url=url, form=form, size=len(raw), sha256=put(self.root, raw), charset="utf-8")

    def registry(self, dol_body=None):
        ogs = table(OGS_HEADERS, [[NAME+"<br>invented street", "invented ID", "Imaginary Agency",
                                   "not displayed", "April 02, 2020"]])
        receipts = dict(ogs=self.receipt(ogs,s.OGS),
                        dol_0=self.receipt(dol_body or dol(),s.DOL,s.dol_form()))
        self.reg = save_capture(self.root,"oversight",receipts,mode="registry",revision=o.REVISION)
        return receipts

    def index(self):
        name = ledger.fiscal_name(2020)
        header = ["Report Parameters", "Number of records: 4", "Test export",
                  "Payments made during: "+name[:-4], "Test date", "",
                  "\t".join('"'+v+'"' for v in ledger.HEADER)]
        rows = [["one","Imaginary Field Inc","04/01/2020","Unit","A","1.00","Test","0"*24+"1"],
                ["one","Imaginary Field Inc","04/02/2020","Unit","B","2.00","Test","0"*24+"1"],
                ["two","Imaginary Field Corporation","04/03/2020","Unit","C","3.00","Test","0"*24+"2"],
                ["three","Imaginary Field Inc","04/03/2020","Unit","D","4.00","Test","0"*24+"3"]]
        p=self.root/"test.zip"
        with ZipFile(p,"w") as z:
            z.writestr(name,"\n".join(header+["\t".join('"'+v+'"' for v in row) for row in rows])+"\n")
        self.lid=ledger.acquire(self.root,2020,p)

    def test_registry_nested_tables_and_boundaries(self):
        receipts=self.registry()
        parsed=s.Page()
        parsed.feed("<table><tr><td>"+dol()+"</td></tr></table>")
        records=s.parse_dol(parsed,receipts["dol_0"]["sha256"],"DOL")[0]
        self.assertEqual(records[0]["start"],"2020-04-02")
        _,data=o.replay(self.root,self.reg)
        self.assertEqual(len(data["items"]),2)
        self.assertEqual(data["items"][0]["name"],NAME)
        self.assertNotIn("invented street",str(data))
        self.index()
        matched=o.registry_match(self.root,self.reg,self.lid)
        data=o.replay(self.root,matched)[1]
        self.assertEqual(data["vendor_ids"],2)
        self.assertEqual(data["contract_references"],2)
        self.assertTrue(all(i["basis"]=="punctuation" for i in data["items"]))
        self.assertFalse(any("Corporation" in i["payee"] for i in data["items"]))
        self.assertEqual(o.relation("2020-04-02","2020-04-02","2020-04-03"),"boundary")
        self.assertEqual(o.relation("2020-04-02","2020-04-01","2020-04-03"),"within_dates")
        self.assertEqual(o.relation("2020-04-04","2020-04-01",None),"after_determination")
        self.assertEqual(o.relation("2020-04-04","2020-04-01","2020-04-03"),"after_end")
        self.assertNotEqual(o.label("AB C"),o.label("A BC"))

    def test_empty_and_error_responses(self):
        for raw, okay in [
            ("<h1>NYSDOL Debarments</h1>Nothing found to display.",True),
            ("Nothing found to display.",False), ("<h1>Access denied</h1>",False),
            ("NYSDOL Debarments At least one search criteria must be entered for WCB",False)]:
            p=s.Page();p.feed(raw)
            if okay:
                self.assertEqual(s.parse_dol(p,"f"*64,"WCB"),([],0,0,0,None))
            else:
                with self.assertRaises(ValueError):s.parse_dol(p,"f"*64,"WCB")
        p=s.Page();p.feed(dol(first=1,end=2,total=2))
        with self.assertRaises(ValueError):s.parse_dol(p,"f"*64,"DOL")

    def test_reject_paging_drift_and_changed_schema(self):
        receipts=self.registry()
        more=self.receipt(dol(first=2,end=2,total=2),s.DOL,s.dol_form())
        cid=save_capture(self.root,"oversight",dict(receipts,dol_1=more),mode="registry",revision=1)
        with self.assertRaises(ValueError):o.replay(self.root,cid)
        altered=dict(receipts)
        altered["ogs"]=self.receipt("<table><tr><td>Changed</td></tr></table>",s.OGS)
        cid=save_capture(self.root,"oversight",altered,mode="registry",revision=1)
        with self.assertRaises(ValueError):o.replay(self.root,cid)
        (self.root/"objects"/receipts["ogs"]["sha256"]).write_bytes(b"changed")
        with self.assertRaises(ValueError):o.replay(self.root,self.reg)

    def test_url_bounds_and_network_validation(self):
        for url in ["http://www.osc.ny.gov/state-agencies/audits/2020/01/01/x",
                    URL+"?secret=x",URL+"#x","https://www.osc.ny.gov.attacker.invalid/"+URL,
                    "https://apps.labor.ny.gov/EDList/Pages/resultsPage.jsp?redirect=x&d-123-p=2",
                    "https://www.osc.ny.gov/files/state-agencies/audits/pdf/../secret.pdf"]:
            self.assertFalse(s.allowed(url))
        self.assertTrue(s.allowed(URL))
        self.assertTrue(s.audit_pdf("https://www.osc.ny.gov/files/state-agencies/audits/2020/pdf/example.pdf"))
        with patch.object(s,"fetch") as network:
            for urls in [[],[URL]*2,["https://invalid.example/x"],[URL]*13]:
                with self.assertRaises(ValueError):o.audit_capture(self.root,urls)
            network.assert_not_called()
        with self.assertRaises(ValueError):s.dol_form("wcbSearch","")

    def test_audit_scope_and_exact_citations(self):
        r=self.receipt(audit(),URL)
        item=o.parse_audit(self.root,r)
        self.assertEqual(item["issued"],"2020-01-01")
        self.assertEqual(item["agency"],"Imaginary Agency")
        self.assertEqual(item["reports"],["2020-S-1"])
        self.assertNotIn("FOOTER ONLY SUBJECT",item["body"])
        self.assertEqual(o.snippets("prefix-01234suffix","01234"),[])
        self.assertTrue(o.snippets(item["body"],"supporting   records"))
        self.assertTrue(o.snippets(item["body"],"FOLLOW-UP"))
        for body in ["<html>Unexpected page",audit().replace('content="'+URL+'"','content="'+URL+'-other"')]:
            with self.assertRaises(ValueError):o.parse_audit(self.root,self.receipt(body,URL))

    def test_library_search_and_agent_opt_in(self):
        r=self.receipt(audit(),URL)
        with patch.object(s,"fetch",return_value=r):
            cid=o.audit_capture(self.root,[URL])
        before={p:p.stat().st_mtime_ns for p in self.root.rglob("*")}
        args=dict(capture=cid,text="follow-up")
        with self.assertRaises(ValueError):mcp.execute(self.root,"nyfi_audit_search",args)
        data=mcp.execute(self.root,"nyfi_audit_search",args,mcp.TOOLS|mcp.OVERSIGHT_TOOLS)
        self.assertEqual(data["total"],1)
        self.assertNotIn("body",data["items"][0])
        self.assertEqual(before,{p:p.stat().st_mtime_ns for p in self.root.rglob("*")})
        with redirect_stdout(StringIO()):
            report.render(self.root,cid)
            report.search(self.root,cid,"follow-up")
            o.verify(self.root,cid)
        path=self.root/"oversight"/cid
        (path/"results.json").write_bytes(b"{}")
        with self.assertRaises(ValueError):o.verify(self.root,cid)
        with patch.object(cli,"ROOT",self.root):
            with self.assertRaises(ValueError):cli.main(["--demo","audit-index"])

    def test_agent_never_rebuilds_missing_index(self):
        self.registry();self.index()
        cid=o.registry_match(self.root,self.reg,self.lid)
        (self.root/"ledgers"/self.lid/"index.sha256").unlink()
        req=dict(jsonrpc="2.0",id=1,method="tools/call",
                 params=dict(name="nyfi_oversight_read",arguments=dict(capture=cid)))
        res=mcp.respond(self.root,req,mcp.TOOLS|mcp.OVERSIGHT_TOOLS)["result"]
        self.assertTrue(res["isError"])
        self.assertFalse((self.root/"ledgers"/self.lid/"index.sha256").exists())

    def test_wcb_replay_requires_original_query(self):
        self.registry()
        r=self.receipt("<h1>NYSDOL Debarments</h1>Nothing found to display.",s.DOL,s.dol_form("wcbSearch",NAME))
        cid=save_capture(self.root,"oversight",{"0":r},mode="wcb",revision=1)
        data=o.replay(self.root,cid)[1]
        self.assertEqual(data["items"][0]["records"],[])
        r["form"]["employerName"]=""
        cid=save_capture(self.root,"oversight",{"0":r},mode="wcb",revision=1)
        with self.assertRaises(ValueError):o.replay(self.root,cid)

    def test_pdf_retains_page_numbers_and_extraction_hash(self):
        url="https://www.osc.ny.gov/files/state-agencies/audits/pdf/invented.pdf"
        r=self.receipt(audit()+f'<a href="{url}">Full report</a>',URL)
        lib=save_capture(self.root,"oversight",{"0":r},mode="audits",revision=1)
        raw=b"%PDF-invented"
        text=b"Invented first page\fSecond page findings\f"
        pdf=dict(url=url,sha256=put(self.root,raw),size=len(raw),extracted=put(self.root,text),
                 extracted_size=len(text),extractor="synthetic",extraction_args=["-layout"])
        cid=save_capture(self.root,"oversight",{"0":pdf},mode="audit_documents",library=lib,revision=1)
        result=o.replay(self.root,cid)[1]["items"]
        self.assertEqual([i["page"] for i in result],[1,2])
        self.assertEqual(result[1]["source"],pdf["sha256"])
        (self.root/"objects"/pdf["extracted"]).write_bytes(b"changed")
        with self.assertRaises(ValueError):o.replay(self.root,cid)

    def test_context_and_approval_dates_keep_source_scopes(self):
        self.registry();self.index()
        full_id="0"*24+"1"
        detail=(f'<a href="contracttransactions.cfm?Contract={full_id}&amp;entitytype=Agency"></a>'
                '<p id="tranactionData">Vendor Name: Imaginary Field Inc<br>Agency Name: Unit<br>'
                'Contract Number: C123456<br>Current Contract Amount: $100<br>Spending to Date: $3</p>'
                '<table id="tableData"><tr><td>Original Contract</td><td>$100</td><td>04/01/2020</td>'
                '<td>04/30/2020</td><td>Invented</td><td>04/03/2020</td></tr></table>'
                '<table id="tableData"><tr><td>Contract Amendment data is not currently available.</td></tr></table>').encode()
        with patch.object(ledger,"fetch",return_value=(detail,dict(url=ledger.DETAIL+full_id))):
            hist=state_checks.capture(self.root,self.lid,[full_id])
        rows=[dict(row_id="invented",contractnumber=full_id,vendor="Imaginary Field Inc",
                   fiscalyear="2020-2021",quarter="1",paymentamount="6")]
        raw=encode(rows)
        receipt=dict(url=state_checks.ogs_url(2020),sha256=put(self.root,raw))
        with patch.object(state_checks.sources,"fetch",return_value=(rows,receipt)):
            check=state_checks.capture(self.root,self.lid,ogs=True)
        r=self.receipt(audit().replace("A separate sample","Imaginary Field Inc C123456. A separate sample"),URL)
        lib=save_capture(self.root,"oversight",{"0":r},mode="audits",revision=1)
        ctx=o.context_capture(self.root,lib,self.reg,check,[hist])
        item=o.replay(self.root,ctx)[1]["items"][0]
        self.assertEqual(len(item["registry_candidates"]),2)
        self.assertEqual(item["audits"][0]["status"],"literal_mention")
        self.assertIn("C123456",item["audits"][0]["short_number_mentions"])
        match=o.registry_match(self.root,self.reg,self.lid)
        awards=o.award_capture(self.root,match,[hist])
        result=o.replay(self.root,awards)[1]["items"]
        aligned=[i for i in result if i["status"]=="date_context"]
        self.assertEqual(len(aligned),2)
        self.assertEqual({i["approval_relation"] for i in aligned},{"after_determination","boundary"})
        with redirect_stdout(StringIO()):
            report.render(self.root,ctx)
            report.render(self.root,awards)
            cli.verify(self.root)
