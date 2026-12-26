from contextlib import redirect_stdout
from email.message import Message
from io import BytesIO, StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from nyfi import __main__ as cli, evidence, project_report, projects, research_report, workbench
from nyfi.store import encode, get, load_capture, put, save_capture


VENDOR = "Invented Engineering, Inc."
NUMBER = "SF123"
HISTORY = "1" * 16
FULL_ID = "0" * 24 + "7"


def html(source="active-consultants", rows=None):
    if rows is None:
        rows = [["Invented project", VENDOR, NUMBER, "01/02/2020", "01/01/2023"]]
    header = projects.CONSULTANT_HEADER if source == "active-consultants" else projects.AWARD_HEADER
    scope = "" if source == "active-consultants" else "From 1/1/2020 to 3/31/2020"
    cells = lambda values, tag: "<tr>" + "".join(f"<{tag}>{value}</{tag}>" for value in values) + "</tr>"
    return (f"<h1>{projects.SOURCES[source][1]}</h1><p>{scope}</p><table>"
            + cells(header, "th") + "".join(cells(row, "td") for row in rows)
            + "</table><p>Last Updated: 01/03/2020 12:00:00 PM</p>")


def history(**changes):
    fields = {"Contract Number": "D0" + NUMBER, "Vendor Name": VENDOR,
              "Agency Name": projects.state_checks.OGS_UNIT}
    fields.update(changes)
    return dict(mode="selected", items=[dict(contract=dict(contract=FULL_ID), status="aligned", issues=[],
                detail=dict(fields=fields, events=[dict(approved="2020-01-03", start="2020-01-02")]))])


class Response(BytesIO):
    status = 200

    def __init__(self, body, content_type="text/html"):
        super().__init__(body)
        self.headers = Message()
        self.headers["Content-Type"] = content_type


class Projects(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def receipt(self, body=None, source="active-consultants", **changes):
        body = html(source) if body is None else body
        raw = body.encode() if isinstance(body, str) else body
        result = dict(url=projects.SOURCES[source][0], retrieved="2020-01-03T12:00:00+00:00", status=200,
                      headers={"Content-Type": "text/html"}, sha256=put(self.root, raw), size=len(raw), charset=None)
        result.update(changes)
        return result

    def register(self, body=None, source="active-consultants"):
        return projects.capture(self.root, source, self.receipt(body, source))

    def test_register_preserves_raw_fields_and_source_row_positions(self):
        cid = self.register(html(rows=[["Invented project", VENDOR, NUMBER, "01/02/2020", "01/01/2023"],
                                       ["&nbsp;"], ["Other project", VENDOR, "SF124", "01/02/2020", "01/01/2023"]]))
        data = projects.verify(self.root, cid)
        self.assertEqual([item["table_row"] for item in data["items"]], [2, 4])
        self.assertEqual(data["items"][0]["fields"]["Consultant"], VENDOR)
        self.assertEqual(data["items"][0]["awarded"], "2020-01-02")
        self.assertEqual(data["source_updated"], "01/03/2020 12:00:00 PM")
        self.assertFalse(data["coverage"]["complete_history"])
        self.assertEqual(data["coverage"]["scope"], "listed_active_contracts")

    def test_award_registers_retain_window_and_signed_currency(self):
        rows = [["12345-C", "Invented facility", VENDOR, "01/02/20", "$1,234.56"]]
        for source in ("construction-awards", "emergency-awards"):
            with self.subTest(source=source):
                cid = self.register(html(source, rows), source)
                data = projects.verify(self.root, cid)
                self.assertEqual(data["items"][0]["amount_cents"], 123456)
                self.assertEqual(data["coverage"]["end"], "2020-03-31")
                self.assertEqual(data["coverage"]["scope"], "published_award_window")

    def test_legacy_encoding_is_explicit_and_original_bytes_unchanged(self):
        raw = html().replace("Invented project", "Invented – project").encode("cp1252")
        receipt = self.receipt(raw)
        cid = projects.capture(self.root, "active-consultants", receipt)
        data = projects.verify(self.root, cid)
        self.assertEqual(data["decoder"], "cp1252")
        self.assertEqual(get(self.root, receipt["sha256"]), raw)
        self.assertIn("–", data["items"][0]["description"])

    def test_layout_failures_are_retained_as_held_responses(self):
        examples = [html().replace("Consultant</th>", "Unknown</th>"), html() + html(), html(rows=[]),
                    html(rows=[["Only one column"]]), html().replace("01/01/2023", "01/01/2019"),
                    html(rows=[["Invented project", "", NUMBER, "01/02/2020", "01/01/2023"]]),
                    html(rows=[["Invented project", VENDOR, NUMBER, "01/02/2020", "01/01/2023"]] * 2)]
        for text in examples:
            with self.subTest(length=len(text)), self.assertRaisesRegex(ValueError, "held"):
                self.register(text)
        captures = list((self.root / "projects").glob("*/manifest.json"))
        self.assertEqual(len(captures), len(examples))
        for manifest in captures:
            data = projects.verify(self.root, manifest.parent.name)
            self.assertEqual((data["mode"], data["items"]), ("held", []))

    def test_award_window_and_amount_fail_closed(self):
        source = "construction-awards"
        valid = html(source, [["12345-C", "Invented facility", VENDOR, "01/02/2020", "$100"]])
        for text in (valid.replace("From 1/1/2020 to 3/31/2020", "Unknown window"),
                     valid.replace("01/02/2020", "04/02/2020"), valid.replace("$100", "($100)"),
                     valid.replace("$100", "unknown")):
            with self.subTest(length=len(text)), self.assertRaisesRegex(ValueError, "held"):
                self.register(text, source)

    def test_table_size_limit_and_unrecognized_encodings(self):
        rows = [["Invented project", VENDOR, f"X{n}", "01/02/2020", "01/01/2023"] for n in range(2001)]
        with self.assertRaisesRegex(ValueError, "held"):
            self.register(html(rows=rows))
        with self.assertRaisesRegex(ValueError, "held"):
            projects.capture(self.root, "active-consultants", self.receipt(charset="invented-codec"))

    def test_only_exact_approved_sources_can_be_imported_or_fetched(self):
        url = projects.SOURCES["active-consultants"][0]
        for changed in (url + "?query=1", url + "#fragment", url.replace("https:", "http:"),
                        url.replace("online2.ogs.ny.gov", "untrusted.invalid")):
            with self.subTest(url=changed), self.assertRaisesRegex(ValueError, "approved"):
                projects.capture(self.root, "active-consultants", self.receipt(url=changed))
        with patch.object(projects, "fetch") as fetch:
            with self.assertRaisesRegex(ValueError, "approved"):
                projects.capture(self.root, "unknown")
            fetch.assert_not_called()

    def test_imported_receipts_require_bounded_sizes_and_aware_timestamps(self):
        for changes in (dict(size=True), dict(size=-1), dict(size=projects.LIMIT + 2),
                        dict(retrieved="2020-01-03T12:00:00"), dict(retrieved="not-a-date")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                projects.capture(self.root, "active-consultants", self.receipt(**changes))
        for changes in (dict(headers=[]), dict(headers={"Content-Type": []}), dict(charset=12)):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "held"):
                projects.capture(self.root, "active-consultants", self.receipt(**changes))

    def test_fetch_has_no_redirects_and_http_denials_are_not_retried(self):
        with patch.object(projects, "build_opener") as opener:
            opener.return_value.open.return_value = Response(html().encode())
            cid = projects.capture(self.root, "active-consultants")
            opener.assert_called_once_with(projects.NoRedirect)
            self.assertEqual(projects.verify(self.root, cid)["mode"], "register")
        url = projects.SOURCES["active-consultants"][0]
        error = HTTPError(url, 403, "Denied", Message(), BytesIO(b"Denied"))
        with patch.object(projects, "build_opener") as opener:
            opener.return_value.open.side_effect = error
            with self.assertRaises(HTTPError):
                projects.capture(self.root, "active-consultants")
            self.assertEqual(opener.return_value.open.call_count, 1)
        held = [p for p in (self.root / "projects").glob("*/manifest.json")
                if json.loads(p.read_bytes())["options"]["mode"] == "held"]
        self.assertEqual(len(held), 1)
        self.assertEqual(projects.verify(self.root, held[0].parent.name)["items"], [])

    def test_number_formats_generate_only_explicit_candidates(self):
        self.assertEqual(projects.proposed_number("active-consultants", "SF123"), "D0SF123")
        self.assertEqual(projects.proposed_number("construction-awards", "12345-C"), "D12345C")
        self.assertEqual(projects.proposed_number("emergency-awards", "EF123-G"), "DEF123G")
        self.assertIsNone(projects.proposed_number("active-consultants", "sf123"))
        self.assertIsNone(projects.proposed_number("construction-awards", "SF123"))
        self.assertIsNone(projects.proposed_number("unknown", "SF123"))

    def test_context_requires_unique_number_label_agency_and_history(self):
        register = projects.replay(self.root, self.register())[1]
        compare = lambda h: projects.compare(register, [(HISTORY, h)])["items"][0]
        self.assertEqual(compare(history())["status"], "context_agrees")
        self.assertEqual(compare(history(**{"Contract Number": "OTHER"}))["status"], "no_number_candidate")
        self.assertEqual(compare(history(**{"Vendor Name": VENDOR + " Subsidiary"}))["status"], "label_needs_review")
        self.assertEqual(compare(history(**{"Agency Name": "Another agency"}))["status"], "agency_needs_review")
        held = history()
        held["items"][0].update(status="review", issues=["history_review"])
        self.assertEqual(compare(held)["status"], "history_needs_review")
        register["items"].append(dict(register["items"][0], vendor="Other party"))
        self.assertEqual(compare(history())["status"], "multiple_number_candidates")

    def test_crossref_replays_offline_and_detects_changed_results(self):
        register = self.register()
        with patch.object(projects.state_checks, "replay", return_value=(self.root, history())) as read:
            cid = projects.crossref(self.root, register, [HISTORY])
            with patch.object(projects, "fetch", side_effect=AssertionError("offline")):
                view = project_report.render(self.root, cid)
                data = projects.verify(self.root, cid)
            self.assertEqual(data["statuses"], {"context_agrees": 1})
            self.assertIn(f"../{register}/manifest.json", view.read_text())
            self.assertTrue(all(call.kwargs == {"allow_build": False} for call in read.call_args_list))
            result = view.with_name("results.json")
            result.write_bytes(encode({"changed": True}))
            with self.assertRaisesRegex(ValueError, "disagree"):
                projects.verify(self.root, cid)

    def test_crossref_rejects_unbounded_duplicate_and_wrong_parents(self):
        register = self.register()
        for captures in ([], [HISTORY, HISTORY], [str(n) for n in range(13)]):
            with self.subTest(count=len(captures)), self.assertRaises(ValueError):
                projects.crossref(self.root, register, captures)
        with patch.object(projects.state_checks, "replay", return_value=(self.root, dict(mode="ogs"))):
            with self.assertRaisesRegex(ValueError, "histories"):
                projects.crossref(self.root, register, [HISTORY])
        with self.assertRaises(ValueError):
            self.register("unrecognized")
        held = next(p.parent.name for p in (self.root / "projects").glob("*/manifest.json")
                    if json.loads(p.read_bytes())["options"]["mode"] == "held")
        with self.assertRaisesRegex(ValueError, "register"):
            projects.crossref(self.root, held, [HISTORY])

    def test_project_claim_pins_table_row_and_keeps_agent_assessment_separate(self):
        cid = self.register()
        project_report.render(self.root, cid)
        claim = evidence.create(self.root, dict(statement="Check the contracting party for an invented project.",
                entity="Invented project", period=dict(start="2020-01-01", end="2020-12-31"), questions=[]))
        ref = dict(kind="project", capture=cid, item=0)
        evidence.append(self.root, claim, dict(reference=ref, quote=VENDOR, stance="context",
                        note="A register label supplies context and requires legal entity review."))
        data = evidence.replay(self.root, claim)[1]
        self.assertEqual(data["items"][0]["citation"]["locator"], dict(item=0, table_row=2))
        self.assertEqual(data["items"][0]["authorship"], "agent_draft")
        self.assertEqual(data["review_gaps"]["identity"], 1)
        with redirect_stdout(StringIO()):
            view = research_report.claim_view(self.root, claim)
        self.assertIn(f"../../projects/{cid}/review.html", (view / "review.html").read_text())
        checkpoint = evidence.checkpoint(self.root, claim)
        self.assertEqual(evidence.verify_checkpoint(self.root, checkpoint), claim)
        with self.assertRaisesRegex(ValueError, "row"):
            evidence.resolve(self.root, dict(ref, item=100))

    def test_html_escapes_untrusted_values_and_workbench_keeps_registers_out_of_audit_search(self):
        cid = self.register(html().replace("Invented project", "&lt;script&gt;invented&lt;/script&gt;"))
        view = project_report.render(self.root, cid)
        text = view.read_text()
        self.assertIn("&lt;script&gt;invented&lt;/script&gt;", text)
        self.assertNotIn("<script>", text)
        inventory = workbench.collect(self.root)
        self.assertTrue(any(capture["kind"] == "projects" for capture in inventory["captures"]))
        self.assertEqual(inventory["documents"], [])

    def test_capital_payment_claim_pins_the_original_response_and_row(self):
        import test_state
        fixture = test_state.StateTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.index(test_state.line())
        root = fixture.root
        rows = [test_state.ogs()]
        receipt = dict(url=projects.state_checks.ogs_url(test_state.YEAR),
                       retrieved="2020-01-03T12:00:00+00:00", sha256=put(root, encode(rows)))
        with patch.object(projects.state_checks.sources, "fetch", return_value=(rows, receipt)):
            comparison = projects.state_checks.capture(root, fixture.lid, ogs=True)
        claim = evidence.create(root, dict(statement="Check one invented capital payment entry.",
                entity="Invented project", period=dict(start="2020-01-01", end="2020-12-31"), questions=[]))
        reference = dict(kind="capital_payment", capture=comparison, item=0)
        evidence.append(root, claim, dict(reference=reference, quote=test_state.PAYEE, stance="context",
                        note="Published amount and quarter require payment-level corroboration."))
        item = evidence.replay(root, claim)[1]["items"][0]
        self.assertEqual(item["citation"]["object"], receipt["sha256"])
        self.assertEqual(item["citation"]["locator"], dict(item=0, row_id="one"))
        self.assertEqual(item["citation"]["publisher_id"], "ogs")
        with self.assertRaisesRegex(ValueError, "row"):
            evidence.resolve(root, dict(reference, item=1))
        with redirect_stdout(StringIO()):
            view = research_report.claim_view(root, claim)
        self.assertIn("retained-source.json", (view / "review.html").read_text())
        (root / "objects" / receipt["sha256"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Integrity"):
            evidence.verify(root, claim)

    def test_cli_import_replay_and_verification_need_no_network(self):
        receipt = self.receipt()
        receipt_file = self.root / "receipt.json"
        receipt_file.write_bytes(encode(receipt))
        with patch.object(cli, "ROOT", self.root), patch.object(projects, "fetch") as fetch, redirect_stdout(StringIO()):
            cli.main(["project-capture", "--source", "active-consultants", "--receipt", str(receipt_file)])
            cid = next((self.root / "projects").iterdir()).name
            cli.main(["project-replay", cid])
            cli.main(["verify"])
            fetch.assert_not_called()
        manifest = load_capture(self.root, "projects", cid)[1]
        original = self.root / "objects" / manifest["sources"]["page"]["sha256"]
        original.write_bytes(b"x" * original.stat().st_size)
        with self.assertRaisesRegex(ValueError, "Integrity"):
            projects.verify(self.root, cid)


if __name__ == "__main__":
    unittest.main()
