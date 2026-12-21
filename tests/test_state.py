from contextlib import closing, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from nyfi import __main__ as cli, mcp, state_checks as checks, state_ledger as ledger, state_report
from nyfi.store import encode, put

YEAR = 2020
ID = "0" * 24 + "7"
OTHER = "0" * 24 + "9"
PAYEE = "Imaginary Orbital Supply"
UNIT = checks.OGS_UNIT


def line(doc="voucher", amount="3.50", cid=ID, paid="04/01/2020", payee=PAYEE, agency=UNIT, vendor="v"):
    return [vendor, payee, paid, agency, doc, amount, "<script>fictitious</script>", cid]


def ogs(row="one", value="3.50", **changes):
    return dict(dict(row_id=row, contractnumber=ID, fiscalyear="2020-2021",
                     quarter="1", paymentamount=value, vendor=PAYEE), **changes)


def page(cid=ID, current="$90.00", agency=UNIT):
    return f"""<a href="contracttransactions.cfm?DocType=pdf&amp;Contract={cid}&amp;entitytype=Agency"></a>
    <p id="tranactionData">Vendor Name: {PAYEE}<br>Agency Name: {agency}<br/>
    Contract Number: Example<br>Current Contract Amount: {current}<br>Spending to Date: $8.00</p>
    <table id="tableData"><tr><td>Original Contract</td><td>$100.00</td><td>04/01/2020</td>
    <td>04/30/2020</td><td>Test</td><td>04/02/2020</td></tr></table>
    <table id="tableData"><tr><td>Amendment</td><td>($10.00)</td><td>06/01/2020</td>
    <td>Revised</td><td>05/15/2020</td></tr></table>""".encode()


class StateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.zip = self.root / "input.zip"

    def archive(self, rows, count=None):
        def quote(fields):
            return "\t".join(f'"{v}"' for v in fields) + "\t"
        name = ledger.fiscal_name(YEAR)
        header = ["Report Parameters", f"Number of records: {len(rows) if count is None else count}",
                  "Test export", "Payments made during: " + name[:-4], "Test date", "", quote(ledger.HEADER)]
        with ZipFile(self.zip, "w") as z:
            z.writestr(name, "\r\n".join(header + list(map(quote, rows))) + "\r\n")

    def index(self, *rows):
        self.archive(rows)
        self.lid = ledger.acquire(self.root, YEAR, self.zip)
        self.path, m, self.db = ledger.connect(self.root, self.lid)
        self.addCleanup(self.db.close)
        return m["options"]["stats"]

    def test_coverage_and_signed_cents(self):
        stats = self.index(line("a", ".01"), line("b", "-.01"), line("c", "bad"),
                           line(cid=ID + "," + OTHER), line(cid=ID + ",Non Contract"),
                           line(cid=""), line(cid="FAKE1-ABC- 7"), line(cid="two", payee="A\tB"))
        self.assertEqual(stats["rows"], 8)
        self.assertEqual(stats["kinds"], dict(direct=3, multiple=1, no_id=1, mixed=1, composite=1, other=1))
        self.assertEqual(stats["unreadable_amounts"], 1)
        results = ledger.find(self.db, contract=ID)["items"]
        self.assertEqual([r["cents"] for r in results], [1, -1, None])
        self.assertEqual(results[-1]["hold"], "incomplete")
        self.assertEqual([r["line"] for r in results], [8, 9, 10])
        self.assertFalse(ledger.find(self.db, query="%")["items"])
        self.assertEqual(ledger.find(self.db, query="orbital")["items"][0]["raw_cents"], 0)
        self.assertTrue(ledger.find(self.db, contract=ID, limit=1)["more"])

    def test_archive_boundaries(self):
        for rows, count in [([line()], 3), ([line(paid="04/01/2021")], 1), ([line()[:-1]], 1)]:
            self.archive(rows, count)
            with self.assertRaises(ValueError):
                ledger.acquire(self.root, YEAR, self.zip)
        with self.assertRaises(ValueError):
            ledger.acquire(self.root, YEAR + 1, self.zip)
        self.assertFalse((self.root / "ledgers").exists())

    def test_network_request_and_integrity(self):
        self.archive([line()])
        data = self.zip.read_bytes()
        with patch.object(ledger, "fetch", return_value=(data, {"size": len(data)})) as download:
            lid = ledger.acquire(self.root, YEAR)
        download.assert_called_once_with(ledger.EXPORT, {"radPageChoice": "entireDB",
                                        "selFiscalYear": ledger.fiscal_name(YEAR) + ".zip"})
        path, m, db = ledger.connect(self.root, lid)
        db.close()
        (path / "index.sqlite3").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            ledger.connect(self.root, lid)
        with closing(ledger.connect(self.root, lid, rebuild=True)[2]) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM payments").fetchone()[0], 1)
        (self.root / "objects" / m["sources"]["archive"]["sha256"]).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            ledger.connect(self.root, lid)

    def test_exact_and_ambiguous(self):
        self.index(line("a"), line("b", "9.00", paid="07/01/2020"))
        def result(*rows):
            return checks.compare_ogs(self.db, list(rows), YEAR)["items"]
        self.assertEqual(result(ogs(vendor=PAYEE.upper()))[0]["candidate"]["line"], 8)
        self.assertEqual(result(ogs(value="9"))[0]["status"], "different_quarter")
        self.assertEqual(result(ogs(value="9", quarter="2"))[0]["candidate"]["line"], 9)
        self.assertEqual(result(ogs(vendor=PAYEE + " Plus"))[0]["status"], "shorter_label")
        self.assertEqual(result(ogs(vendor="Someone else"))[0]["status"], "label_difference")
        self.assertEqual(result(ogs(contractnumber="7"))[0]["status"], "unsupported_key")
        self.assertEqual(result(ogs(contractnumber=OTHER))[0]["status"], "no_direct_id")
        self.assertEqual(result(ogs(value="3.49"))[0]["difference_cents"], 1)
        self.assertEqual(result(ogs(), ogs("two", "3.49"))[1]["remaining_lines"], [])
        twice = result(ogs(), ogs("two"))
        self.assertTrue(all(i["status"] == "multiple_ogs" and "candidate" not in i for i in twice))
        for rows in ([ogs(), ogs()], [ogs(fiscalyear="1998-1999")], [ogs()] * (checks.CAP+1)):
            with self.assertRaises(ValueError):
                result(*rows)
        self.assertEqual([checks.quarter(f"2021-{month}-01") for month in ("01","03","04","07","10")],
                         [4, 4, 1, 2, 3])

    def test_never_sum_arbitrary_lines(self):
        self.index(line("a", "1"), line("a", "2.5", agency=UNIT.upper()), line("b", "6"))
        items = checks.compare_ogs(self.db, [ogs(), ogs("x", "7"), ogs("y", "1")], YEAR)["items"]
        self.assertEqual([i["status"] for i in items], ["possible_split", "amount_unresolved", "document_review"])
        self.assertEqual([p["line"] for p in items[0]["documents"][0]], [8, 9])
        self.assertFalse(any("candidate" in i for i in items))
        self.assertEqual(ledger.find(self.db, repeated=True)["items"], [])

    def test_repeat_separate_from_proof(self):
        self.index(line("a"), line("b"), line("c", "8"), line("d", "4"))
        self.assertEqual(checks.sample(self.db), [ID])
        self.assertEqual(ledger.find(self.db, repeated=True)["items"][0]["groups_found"], 1)
        self.assertEqual(checks.compare_ogs(self.db, [ogs()], YEAR)["statuses"], {"multiple_osc": 1})
        with patch.object(ledger, "fetch") as fetch:
            for ids in [[ID, OTHER], [ID, ID], ["bad"], [str(i).zfill(25) for i in range(13)]]:
                with self.assertRaises(ValueError):
                    checks.capture(self.root, self.lid, ids)
            fetch.assert_not_called()

    def test_transaction_timing_and_fail_closed(self):
        self.index(*(line(str(i), paid=day+"/2020") for i, day in enumerate(
            ("04/01", "04/30", "05/01", "06/01", "06/02"))))
        detail = checks.compare_contract(self.db, ID, page())
        self.assertEqual(detail["timing"], dict(before_approval=1, within_recorded_term=2,
                                                later_extension=1, after_recorded_end=1))
        self.assertEqual(detail["detail"]["lifetime"], 800)
        for body, issue in [(page(OTHER), "unconfirmed_page"), (b"<html>Error", "unconfirmed_page"),
                            (page(current="$1.00"), "history_review"), (page(agency="Other"), "agency_difference")]:
            result = checks.compare_contract(self.db, ID, body)
            self.assertIn(issue, result["issues"])
            self.assertEqual(result["timing"], {"unassessed": 5})

    def test_shared_parties(self):
        self.index(line("a"), line("b", vendor="other"))
        self.assertIn("shared_id", checks.compare_contract(self.db, ID, page())["issues"])

    def test_reports_and_offline_replay(self):
        self.index(line())
        with patch.object(ledger, "fetch", return_value=(page(), {"url": ledger.DETAIL + ID})):
            cid = checks.capture(self.root, self.lid, [ID])
        body = encode([ogs(vendor="<script>")])
        receipt = dict(url=checks.ogs_url(YEAR), sha256=put(self.root, body))
        with patch.object(checks.sources, "fetch", return_value=(json.loads(body), receipt)):
            oid = checks.capture(self.root, self.lid, ogs=True)
        with redirect_stdout(StringIO()), patch.object(cli, "ROOT", self.root):
            cli.main(["state-find", "--ledger", self.lid, "--contract", ID])
            state_report.overview(self.root, self.lid)
            for capture in [cid, oid]:
                cli.main(["state-replay", capture])
                text = (self.root / "state_checks" / capture / "review.html").read_text()
                self.assertIn("&lt;script&gt;", text)
                self.assertNotIn("<script>", text)
            cli.verify(self.root)
            (self.root / "state_checks" / oid / "results.json").write_bytes(b"{}")
            with self.assertRaises(ValueError):
                cli.verify(self.root)
            (self.root / "objects" / receipt["sha256"]).write_bytes(b"[]")
            with self.assertRaises(ValueError):
                checks.replay(self.root, oid)
            with self.assertRaises(ValueError):
                cli.main(["--demo", "state-ogs", "--ledger", self.lid])

    def test_agent_requires_opt_in_and_never_rebuilds(self):
        self.index(line())
        tools = mcp.TOOLS | mcp.STATE_TOOLS
        args = dict(ledger=self.lid, contract=ID)
        with self.assertRaises(ValueError):
            mcp.execute(self.root, "nyfi_state_find", args)
        before = {p: p.stat().st_mtime_ns for p in self.root.rglob("*")}
        result = mcp.execute(self.root, "nyfi_state_find", args, tools)
        self.assertEqual(result["items"][0]["line"], 8)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.root.rglob("*")})
        (self.path / "index.sha256").unlink()
        with self.assertRaises(ValueError):
            mcp.execute(self.root, "nyfi_state_find", args, tools)
        self.assertFalse((self.path / "index.sha256").exists())

    def test_trace_includes_blank_and_mixed_references(self):
        self.index(line("a"), line("b", "5", cid=""), line("c", "7", cid=ID + ",Non Contract"),
                   line("d", "5", cid="", vendor="unrelated"))
        body = encode([ogs(value="5")])
        receipt = dict(url=checks.ogs_url(YEAR), sha256=put(self.root, body))
        with patch.object(checks.sources, "fetch", return_value=(json.loads(body), receipt)):
            oid = checks.capture(self.root, self.lid, ogs=True)
        _, result = checks.trace(self.root, oid, self.lid)
        self.assertEqual(result["rows"], 4)
        self.assertEqual(result["items"]["one"]["lines"], [
            dict(line=9, kind="no_id", amount_agrees=True, mentions_contract=False),
            dict(line=10, kind="mixed", amount_agrees=False, mentions_contract=True)])
        tools = mcp.STATE_TOOLS | mcp.TOOLS
        self.assertEqual(mcp.execute(self.root, "nyfi_state_captures", {}, tools)["total"], 2)
        self.assertEqual(mcp.execute(self.root, "nyfi_state_check", {"capture": oid}, tools)["statuses"],
                         {"amount_unresolved": 1})
