"""Synthetic examples only. No network or live workspace access."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from nyfi import checkbook as cb, checks, demo, report, store


def prime(**overrides):
    values = dict(prime_contract_id="CT19992025001", prime_contract_pin="999EXAMPLE",
                  prime_contracting_agency="Department of Examples", prime_vendor="Example Supply",
                  prime_contract_registration_date="2025-02-01", prime_contract_start_date="2025-02-01",
                  prime_contract_end_date="2025-06-30", prime_contract_version="3",
                  prime_contract_original_amount="1000.50", prime_contract_current_amount="1200",
                  prime_vendor_spent_to_date="75", sub_vendor="-")
    return {**values, **overrides}


def payment(**overrides):
    values = dict(contract_id="CT19992025001", agency="Department of Examples",
                  payee_name="EXAMPLE SUPPLY", issue_date="2025-03-04", document_id="SAMPLE-1",
                  spending_category="Contracts", sub_vendor="No", check_amount="75")
    return {**values, **overrides}


def notice(**overrides):
    values = dict(agency_name="Examples", pin="999EXAMPLE", vendor_name="example supply",
                  contract_amount="1001", start_date="2025-02-08", row_id="x")
    return {**values, **overrides}


def response(query, rows):
    kind = ET.fromstring(query).findtext("type_of_data")
    scope = "contract_transactions" if kind == "Contracts" else "spending_transactions"
    out = ET.fromstring(f"<response><status><result>success</result></status>"
                        f"<request_criteria>{query}</request_criteria><result_records>"
                        f"<record_count>{len(rows)}</record_count><{scope}/></result_records></response>")
    for r in rows:
        tx = ET.SubElement(out.find(".//" + scope), "transaction")
        for name in cb.COLUMNS[kind].split():
            ET.SubElement(tx, name).text = r.get(name, "")
    return ET.tostring(out)


class Linking(unittest.TestCase):
    def test_unique_scoped_registration_and_rounding(self):
        reg, skipped = cb.contracts([prime(), prime(sub_vendor="Another"), prime(prime_contract_id="OTHER")], "999")
        self.assertEqual(skipped, {"other_document": 1, "sub_or_unknown": 1})
        match = cb.compare_notice(notice(), reg)
        self.assertEqual(match["status"], "aligned")
        self.assertEqual(match["candidates"][0]["amount_basis"], "whole_dollar")
        self.assertEqual(cb.compare_notice(notice(pin="OTHER"), reg)["status"], "pin_conflict")
        for row in [notice(agency_name="Wrong"), notice(start_date="2024-12-01"),
                    notice(start_date="2025-08-12"), notice(vendor_name="Example Supply LLC"),
                    notice(contract_amount="1000"), notice(contract_amount="1200")]:
            self.assertEqual(cb.compare_notice(row, reg)["status"], "unmatched")

    def test_shared_keys_and_versions(self):
        reg, _ = cb.contracts([prime(), prime(prime_contract_version="2")], "999")
        self.assertFalse(reg)
        reg, _ = cb.contracts([prime(), prime(prime_contract_id="CT19992025002")], "999")
        self.assertEqual(cb.compare_notice(notice(), reg)["status"], "ambiguous")
        reg, _ = cb.contracts([prime()], "999")
        notices = [dict(source="nyc", fields=notice(row_id=k), offset=0, page="test") for k in "ab"]
        matches = checks.notice_links(notices, reg, "999")
        self.assertTrue(all(m["status"] == "shared_registration" for m in matches.values()))

    def test_splits_credits_and_post_term_payment(self):
        lines = [payment(check_amount="60"), payment(check_amount="30"),
                 payment(document_id="SECOND", check_amount="-15", issue_date="2025-07-05")]
        result = cb.reconcile(prime(), lines)
        self.assertEqual(result["status"], "balanced")
        self.assertEqual(result["accepted_cents"], 7500)
        self.assertEqual(result["documents"], 2)
        self.assertTrue(result["accepted"][-1]["outside_term"])

    def test_ambiguous_identical_lines_cannot_balance(self):
        lines = [payment(check_amount="37.50"), payment(check_amount="37.5")]
        result = cb.reconcile(prime(), lines)
        self.assertEqual(result["raw_cents"], 7500)
        self.assertEqual(result["status"], "review")
        self.assertEqual(len(result["held"]), 2)
        self.assertIsNone(result["difference_cents"])
        lines[0]["budget_code"] = "B"
        self.assertEqual(cb.reconcile(prime(), lines)["status"], "balanced")

    def test_no_rows_and_fail_closed(self):
        self.assertEqual(cb.reconcile(prime(prime_vendor_spent_to_date="0"), [])["status"], "no_rows")
        self.assertEqual(cb.reconcile(prime(), [])["status"], "difference")
        for col, bad in dict(agency="Other", payee_name="Unknown", contract_id="Other",
                             sub_vendor="Yes", issue_date="?", document_id="", check_amount="1.001",
                             spending_category="Other").items():
            self.assertEqual(cb.reconcile(prime(), [payment(**{col: bad})])["status"], "review")
        self.assertEqual(cb.reconcile(prime(), [payment(check_amount="75.01")])["difference_cents"], 1)

    def test_invalid_response_cannot_become_zero(self):
        q = cb.request("Contracts", agency="999", year=2025)
        good = response(q, [prime()])
        self.assertEqual(cb.parse(good, q)[0]["offset"], 0)
        for body in [b"<!DOCTYPE a>" + good, good.replace(b"success", b"failure"),
                     good.replace(b"<record_count>1", b"<record_count>2"),
                     good.replace(b"999", b"998"), good.replace(b"<prime_contract_pin>", b"<wrong>")]:
            with self.assertRaises(ValueError):
                cb.parse(body, q)
        with patch.object(cb, "CAP", 1), self.assertRaises(ValueError):
            cb.parse(good, q)
        with self.assertRaises(ValueError):
            cb.request("Spending", contract="../anything")

    def test_prior_filing_is_only_context(self):
        row = dict(vendor_name="Example", authority_name="Demo", procurement_description="Service",
                   award_date="2021-01-01", fiscal_year_end_date="2025-12-31", contract_amount="80",
                   amount_expended_to_date="300", amount_expended_for_fiscal_year="80", row_id="A")
        previous = dict(row, fiscal_year_end_date="2024-12-31", row_id="B")
        result = checks.roll_forward(row, [previous])
        self.assertTrue(result["annual_equals_value"] and result["repeated_annual"])
        self.assertEqual(result["difference_cents"], -8000)
        self.assertEqual(checks.roll_forward(row, [previous, previous])["status"], "ambiguous")
        self.assertEqual(checks.roll_forward(row, [dict(previous, award_date="other")])["status"], "unmatched")
        self.assertEqual(checks.roll_forward(row, [dict(previous, amount_expended_to_date="220")])["status"],
                         "consistent")

    def test_replay_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            run = demo.demo(root)
            _, manifest = store.load_capture(root, "runs", run)
            def collect(root, query):
                rows = [prime()] if "Contracts" in query else [payment()]
                body = response(query, rows)
                return dict(request=query, sha256=store.put(root, body), url=cb.API, status=200, size=len(body))
            with patch.object(cb, "collect", side_effect=collect):
                with self.assertRaises(ValueError):
                    checks.register(root, run, "999", 2025)
                fixture = store.save_capture(root, "runs", manifest["sources"], synthetic=False)
                reg = checks.register(root, fixture, "999", 2025)
                cap = checks.payments(root, reg, ["CT19992025001"])
                with self.assertRaises(ValueError):
                    checks.payments(root, reg, ["CT19992025002"])
            _, result = checks.replay(root, cap)
            self.assertEqual(result["results"]["CT19992025001"]["status"], "balanced")
            body = next(iter(result["sources"].values()))["sha256"]
            (root / "objects" / body).write_bytes(b"changed")
            with self.assertRaises(ValueError):
                checks.replay(root, cap)

    def test_document_receipt_and_board_escaping(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            run = demo.demo(root)
            analysis = report.replay(root, run)
            lead = analysis[3][0]["id"]
            doc, receipt, note = (root / f for f in ("doc", "receipt", "note"))
            doc.write_bytes(b"sample")
            note.write_text("</script><script>untrusted</script>")
            receipt.write_text(json.dumps(dict(url="https://example.invalid/record", size=6,
                                                sha256=store.digest(b"sample"), retrieved=store.now())))
            checks.reference(root, run, lead, doc, receipt, note)
            board = report.render(root, analysis).read_text()
            self.assertNotIn(note.read_text(), board)
            self.assertIn("Document observation", board)
            doc.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                checks.reference(root, run, lead, doc, receipt, note)
