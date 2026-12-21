import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nyfi import cases, demo, discovery, report, rules, sources, store


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run = demo.demo(self.root)
        self.data = report.replay(self.root, self.run)
        self.path, self.manifest, self.rows, self.leads, _ = self.data

    def assert_codes(self, expected):
        leads, _ = rules.analyze(self.rows)
        self.assertCountEqual([lead["code"] for lead in leads], expected)

    def test_screens_replay_and_citations(self):
        self.assert_codes(["notice", "total", "bids", "market"])
        for lead in self.leads:
            for row in lead["rows"]:
                raw = store.get(self.root, row["page"])
                self.assertEqual(json.loads(raw)[row["offset"]], row["fields"])
        other = demo.demo(self.root)
        self.assertNotEqual(other, self.run)
        self.assertEqual(report.replay(self.root, other)[3], self.leads)
        self.assertNotEqual(rules.analyze(self.rows, False)[0][0]["id"], self.leads[0]["id"])

    def test_money_exactness(self):
        self.assertEqual(rules.cents("$1,234.56"), 123456)
        self.assertEqual(rules.cents("120.1000"), 12010)
        self.assertEqual(rules.cents("-10.9"), -1090)
        for bad in ("$-", None, "12,00", "", "1.001", "NaN", "5e2", True):
            self.assertIsNone(rules.cents(bad))

    def test_both_amount_floors_and_missing_zero(self):
        self.assertTrue(rules.exceeds(11_000_000, 10_000_000, 10))
        self.assertFalse(rules.exceeds(10_999_999, 10_000_000, 10))
        self.assertFalse(rules.exceeds(11_000_001, 10_000_001, 10))
        self.assertFalse(rules.exceeds(2_000_000, 0, 10))
        self.assertFalse(rules.exceeds(None, 1, 10))

    def test_avoid_duplicate_invoices_and_group_collisions(self):
        state = [r["fields"] for r in self.rows if r["source"] == "state"]
        state[1]["transaction_number"] = state[0]["transaction_number"]
        city = [r["fields"] for r in self.rows if r["source"] == "nyc"]
        city[0]["agency_name"] = "A different buyer"
        self.assert_codes(["total", "market"])

    def test_explanation_and_changed_pin_amounts(self):
        for row in self.rows:
            f = row["fields"]
            if row["source"] == "local":
                f["fmv_explanation"] = "Change order"
            if row["source"] == "nyc":
                f["contract_amount"] = "50000"
            if row["source"] == "state":
                f["amount_expended_to_date"] = None
        self.assert_codes(["bids"])

    def test_history_and_scoped_packet(self):
        lead = self.leads[0]
        doc = self.root / "input.txt"
        doc.write_text("Test material")
        cases.review(self.root, self.run, lead["id"], "checking", "Check a record", doc, "Sample")
        cases.review(self.root, self.run, lead["id"], "explained", "A correction was issued.")
        self.assertEqual(report.replay(self.root)[3][0]["status"], "explained")
        path = cases.packet(self.root, self.path, self.manifest, lead)
        self.assertFalse(list(path.glob("*.bin")))
        self.assertIn("SYNTHETIC", (path / "summary.txt").read_text())
        self.assertNotIn("Transit Authority", (path / "exhibits.json").read_text())
        path = cases.packet(self.root, self.path, self.manifest, lead, True)
        self.assertEqual(next(path.glob("*.bin")).read_bytes(), doc.read_bytes())
        (path / "exhibits.json").write_text("changed")
        with self.assertRaises(ValueError):
            cases.verify_packet(path)
        next((self.root / "reviews" / lead["id"]).glob("*.json")).write_text("{}")
        with self.assertRaises(ValueError):
            cases.history(self.root, lead["id"])

    def test_capture_and_manifest_integrity(self):
        (self.root / "objects" / self.rows[0]["page"]).write_text("[]")
        with self.assertRaises(ValueError):
            report.replay(self.root, self.run)
        (self.path / "manifest.json").write_text("{}")
        with self.assertRaises(ValueError):
            store.load_capture(self.root, "runs", self.run)
        with self.assertRaises(ValueError):
            store.get(self.root, "../private")

    def test_offline_board_and_index(self):
        self.leads[0]["vendor"] = "</script><script>alert('example')</script>"
        page = report.render(self.root, self.data).read_text()
        self.assertNotIn(self.leads[0]["vendor"], page)
        self.assertNotIn("innerHTML", page)
        self.assertIn("default-src 'none'", page)
        db = sqlite3.connect(self.path / "index.sqlite3")
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT count(*) FROM records").fetchone(), (6,))
        self.assertEqual(db.execute("SELECT count(*) FROM citations").fetchone(), (7,))

    def fake_page(self, rows):
        body = store.encode(rows)
        return rows, dict(size=len(body), sha256=store.put(self.root, body))

    @patch.object(sources, "PAGE", 2)
    def test_bounded_paging(self):
        batches = [self.fake_page([{"row_id": i} for i in v]) for v in ("ab", "cd")]
        with patch.object(sources, "fetch", side_effect=batches) as fetch, patch("time.sleep"):
            capture = sources.run(self.root, ["state"], 3, 2024)
        self.assertIn("%24offset=2", fetch.call_args.args[1])
        self.assertIn("2025-01-01", fetch.call_args.args[1])
        self.assertNotIn("vendor_address", fetch.call_args.args[1])
        _, manifest = store.load_capture(self.root, "runs", capture)
        self.assertTrue(manifest["sources"]["state"]["truncated"])
        rows = sources.read_rows(self.root, manifest)
        self.assertEqual([r["fields"]["row_id"] for r in rows], list("abc"))

    def test_duplicate_api_rows_fail_closed(self):
        rows = [{"row_id": "repeat"}] * 2
        with patch.object(sources, "fetch", return_value=self.fake_page(rows)):
            with self.assertRaises(ValueError):
                sources.collect(self.root, "nyc", 2, None)

    def test_model_is_local_cached_and_constrained(self):
        entry = dict(metadata=dict(domain=sources.NYS),
                     resource=dict(name="Sample data", id="abcd-1234",
                                   columns_field_name=["vendor_name", "amount", "pin", "year"]))
        body = store.encode({"results": [entry]})
        cap = store.save_capture(self.root, "catalogs", {sources.NYS: {"sha256": store.put(self.root, body)}})
        with patch("http.client.HTTPConnection") as conn:
            res = conn.return_value.getresponse.return_value
            res.status = 200
            res.read.return_value = store.encode({"choices": [{"message": {"content": '{"tag":"award"}'}}]})
            for _ in range(2):
                _, results = discovery.shortlist(self.root, cap, "example")
                self.assertEqual(results[0]["score"], 4)
                self.assertEqual(results[0]["model_hint"], "award")
            conn.assert_called_once_with("127.0.0.1", 8080, timeout=120)
            res.read.return_value = store.encode({"choices": [{"message": {"content": '{"tag":"go online"}'}}]})
            with self.assertRaises(ValueError):
                discovery.classify("example", 8080, {})


if __name__ == "__main__":
    unittest.main()
