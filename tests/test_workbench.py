from contextlib import redirect_stdout
from html.parser import HTMLParser
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

from nyfi import __main__ as cli, county, evidence, oversight, oversight_report, research_report
from nyfi import demo, state_report, workbench as w
from nyfi.store import atomic, digest, encode, put, save_capture

CURL = county.OSC+"/local-government/audits/county/2020/01/02/invented-review"
CPDF = county.OSC+"/files/local-government/audits/2020/pdf/invented-review.pdf"
SURL = county.OSC+"/state-agencies/audits/2020/01/02/invented-review"
SPDF = county.OSC+"/files/state-agencies/audits/2020/pdf/invented-review.pdf"
TEXT = "Invented supplier kept supporting records.\f\fManagement described improved procedures.\f"


class Markup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.ids, self.tags = [], [], []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        attrs = dict(attrs)
        if "href" in attrs:
            self.links.append(attrs["href"])
        if "id" in attrs:
            self.ids.append(attrs["id"])


class Workbench(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def receipt(self, body, url):
        raw = body.encode() if isinstance(body, str) else body
        return dict(url=url, sha256=put(self.root, raw), size=len(raw), charset="utf-8")

    def county(self, text=TEXT, title="Invented County review", original=b"%PDF-invented-county"):
        idx = self.receipt(f'<div class="views-row"><div>County | Purchasing</div><h3><a href="{CURL}">{title}</a></h3></div>',
                           county.index_url("osc"))
        self.cindex = save_capture(self.root, "county", {"0": idx}, mode="index", source="osc", revision=1)
        html = (f'<meta property="og:url" content="{CURL}"><meta property="og:title" content="{title}">'
                '<article><div class="field--name-field-issued-date">Issued Date January 02, 2020</div>'
                '<div class="field--name-body">Invented procurement review describes record retention, '
                'supporting documents and management procedures. This is a wholly synthetic test narrative.</div></article>'
                f'<a href="{CPDF}">Full report</a>')
        self.clibrary = save_capture(self.root, "county", {"0": self.receipt(html, CURL)},
                                     mode="reports", index=self.cindex, revision=1)
        receipt = self.receipt(original, CPDF)
        receipt.update(extracted=put(self.root, text.encode()), extracted_size=len(text.encode()), extractor="synthetic")
        self.cdoc = save_capture(self.root, "county", {"0": receipt}, mode="documents", library=self.clibrary, revision=1)
        self.creceipt = receipt

    def state(self, text=TEXT, original=b"%PDF-invented-state"):
        html = (f'<meta property="og:url" content="{SURL}"><meta property="og:title" content="Invented state review">'
                '<article><div class="field--name-field-issued-date">Issued Date January 02, 2020</div>'
                '<div class="field--name-field-ctsga-agency-authority">Agency/Authority Invented unit</div>'
                '<div class="field--name-body">Invented state procurement review describes the supporting documentation '
                'and procedures available for inspection. This narrative supplies synthetic test data only.</div></article>'
                f'<a href="{SPDF}">Full report</a>')
        self.slibrary = save_capture(self.root, "oversight", {"0": self.receipt(html, SURL)}, mode="audits", revision=1)
        receipt = self.receipt(original, SPDF)
        receipt.update(extracted=put(self.root, text.encode()), extracted_size=len(text.encode()), extractor="synthetic")
        self.sdoc = save_capture(self.root, "oversight", {"0": receipt}, mode="audit_documents", library=self.slibrary, revision=1)

    def claim(self):
        cid = evidence.create(self.root, dict(statement="Examine supporting records.", entity="Invented program",
                              period=dict(start="2020-01-01", end="2020-12-31"), questions=["Which invoice is retained?"]))
        evidence.append(self.root, cid, dict(reference=dict(kind="county", capture=self.cdoc, item=0),
                        quote="Invented supplier kept supporting records.", stance="context", note="Synthetic draft."))
        return cid

    def snapshots(self):
        return {str(p.relative_to(self.root)): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in self.root.rglob("*") if p.is_file()}

    def test_empty_workspace_has_actionable_offline_view(self):
        with redirect_stdout(StringIO()):
            result = w.build(self.root)
        self.assertEqual(result["captures"], [])
        html = (self.root/"index.html").read_text()
        self.assertIn("No retained report libraries", html)
        self.assertIn("No private claims", html)
        self.assertIn("python3 -m nyfi verify", html)
        self.assertEqual(w.search(w.collect(self.root), "invented phrase")["total"], 0)

    def test_collection_does_not_write_or_contact_sources(self):
        self.county(); self.state(); self.claim()
        before = self.snapshots()
        with patch.object(county, "fetch") as county_net, patch.object(oversight.source, "fetch") as state_net, \
             patch.object(oversight.state_ledger, "connect") as ledger:
            data = w.collect(self.root)
        self.assertEqual(len(data["issues"]), 0)
        self.assertEqual(self.snapshots(), before)
        county_net.assert_not_called(); state_net.assert_not_called(); ledger.assert_not_called()

    def test_cross_library_search_keeps_original_pdf_pages(self):
        self.county(); self.state()
        data = w.collect(self.root)
        result = w.search(data, "SUPPORTING    records")
        self.assertEqual(result["total"], 2)
        self.assertEqual({i["page"] for i in result["items"]}, {1})
        self.assertEqual({r["kind"] for i in result["items"] for r in i["references"]}, {"county", "oversight"})
        for item in result["items"]:
            ref = item["references"][0]
            body, citation = evidence.resolve(self.root, {k: ref[k] for k in ("kind", "capture", "item")})
            self.assertIn("supporting records", body)
            self.assertEqual(citation["object"], item["object"])
            self.assertEqual(citation["locator"]["pdf_page"], item["page"])
            self.assertEqual(citation["published"], ref["published"])

    def test_mirrored_objects_retain_every_capture_reference(self):
        self.county(original=b"%PDF-identical-mirror"); self.state(original=b"%PDF-identical-mirror")
        duplicate = save_capture(self.root, "county", {"0": self.creceipt}, mode="documents", library=self.clibrary, revision=1)
        result = w.search(w.collect(self.root), "supporting records")
        self.assertEqual(result["total"], 1)
        self.assertEqual({r["capture"] for r in result["items"][0]["references"]}, {self.cdoc, self.sdoc, duplicate})
        self.assertEqual(len(w.search(w.collect(self.root), "supporting records", kind="county")["items"][0]["references"]), 2)

    def test_different_extractions_of_one_original_stay_separate(self):
        self.county()
        raw = TEXT.replace("kept", "had").encode()
        receipt = dict(self.creceipt, extracted=put(self.root, raw), extracted_size=len(raw))
        save_capture(self.root, "county", {"0": receipt}, mode="documents", library=self.clibrary, revision=1)
        with redirect_stdout(StringIO()):
            inventory = w.build(self.root)
        self.assertEqual(inventory["pdf_pages"], 2)
        self.assertEqual(inventory["pdf_page_versions"], 4)
        self.assertEqual(w.search(w.collect(self.root), "supporting records")["total"], 2)

    def test_pending_pdf_and_empty_extractor_segments_are_distinct(self):
        self.county()
        data = w.collect(self.root)
        row = data["queue"][0]
        self.assertEqual(row["status"], "inspect_extraction")
        self.assertEqual(row["empty_segments"], 1)
        self.assertEqual(row["attachments"][0]["versions"][0]["text_pages"], 2)
        (self.root/"county"/self.cdoc/"manifest.json").unlink()
        data = w.collect(self.root)
        self.assertEqual(data["queue"][0]["status"], "pdf_text_pending")
        self.assertEqual(data["queue"][0]["pending"], 1)
        self.assertEqual(data["issues"][0]["capture"], self.cdoc)

    def test_bad_objects_block_search_unless_partial_is_explicit(self):
        self.county(); self.state()
        (self.root/"objects"/self.creceipt["sha256"]).write_bytes(b"damaged")
        data = w.collect(self.root)
        self.assertEqual(data["issues"][0]["capture"], self.cdoc)
        with self.assertRaisesRegex(ValueError, "need repair"):
            w.search(data, "supporting records")
        result = w.search(data, "supporting records", allow_partial=True)
        self.assertTrue(result["partial"])
        self.assertEqual(result["total"], 1)
        self.assertEqual(len(result["omitted"]), 1)
        self.assertFalse(w.search(data, "supporting records", kind="oversight")["partial"])
        with redirect_stdout(StringIO()):
            w.find(self.root, "supporting records", allow_partial=True)
        self.assertIn("Partial search", (self.root/"workbench/search.html").read_text())

    def test_result_disagreement_is_visible_and_does_not_get_overwritten(self):
        self.county()
        path = self.root/"county"/self.cdoc/"results.json"
        path.write_text("{}")
        before = path.read_bytes()
        data = w.collect(self.root)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(data["queue"][0]["pending"], 1)
        self.assertTrue(any(i["capture"] == self.cdoc for i in data["issues"]))

    def test_search_normalization_boundaries_literal_metacharacters_and_pagination(self):
        self.county(text="Exact a.*b sample.\fExact A.*B sample.\fExact a.*b sample.\f")
        data = w.collect(self.root)
        one = w.search(data, "a.*b", limit=1)
        two = w.search(data, "a.*b", limit=1, offset=1)
        self.assertEqual(one["total"], 3)
        self.assertTrue(one["more"])
        self.assertNotEqual(one["items"][0]["page"], two["items"][0]["page"])
        self.assertEqual(w.search(data, "a.*bc")["total"], 0)
        self.assertEqual(w.search(data, "a.*b", offset=200)["items"], [])
        for query in ("x", " "*5, None, "a"*121):
            with self.assertRaises(ValueError): w.search(data, query)
        for options in ({"limit": True}, {"offset": -1}, {"kind": "unknown"}):
            with self.assertRaises(ValueError): w.search(data, "exact", **options)

    def test_catalog_titles_and_claim_notes_do_not_enter_text_search(self):
        self.county(title="Catalog-only specialphrase")
        cid = self.claim()
        evidence.append(self.root, cid, dict(note="Private-only specialphrase"), evidence.replay(self.root, cid)[1]["items"][0]["id"])
        data = w.collect(self.root)
        self.assertEqual(w.search(data, "specialphrase")["total"], 0)
        self.assertEqual(len(data["discovery"]), 1)
        self.assertTrue(data["discovery"][0]["retained_snapshot"])

    def test_acquisition_receipts_are_checked_and_counted(self):
        self.county()
        event = county.record_attempt(self.root, self.receipt("synthetic denied", county.index_url("osc")), 0, "http_error")
        data = w.collect(self.root)
        self.assertEqual(data["attempts"], {"http_error": 1})
        (self.root/"acquisitions"/(event+".json")).write_text("{}")
        self.assertEqual(w.collect(self.root)["issues"][0]["kind"], "acquisitions")

    def test_retained_county_pdf_without_text_remains_an_acquisition_gap(self):
        url = county.ERIE_INDEX.rsplit("/", 1)[0]+"/sites/www4.erie.gov.comptroller/files/invented-review.pdf"
        index = save_capture(self.root, "county", {"0": self.receipt(f'<a href="{url}">Invented county report</a>', county.ERIE_INDEX)},
                             mode="index", source="erie", revision=1)
        library = save_capture(self.root, "county", {"0": self.receipt(b"%PDF-invented-direct", url)},
                               mode="reports", index=index, revision=1)
        data = w.collect(self.root)
        self.assertEqual(data["issues"], [])
        self.assertEqual(data["queue"][0]["library"], library)
        self.assertEqual(data["queue"][0]["status"], "pdf_text_pending")
        self.assertTrue(data["queue"][0]["attachments"][0]["retained_in_library"])
        self.assertEqual(data["documents"], [])

    def test_report_without_recognized_attachments_does_not_appear_complete(self):
        self.state()
        manifest = json.loads((self.root/"oversight"/self.slibrary/"manifest.json").read_bytes())
        original = (self.root/"objects"/manifest["sources"]["0"]["sha256"]).read_bytes()
        raw = original.replace(f'<a href="{SPDF}">Full report</a>'.encode(), b"")
        library = save_capture(self.root, "oversight", {"0": self.receipt(raw, SURL)}, mode="audits", revision=1)
        q = next(q for q in w.collect(self.root)["queue"] if q["library"] == library)
        self.assertEqual(q["status"], "attachment_links_missing")
        self.assertEqual(q["attachments"], [])

    def test_invalid_mode_and_journal_fields_become_repair_items(self):
        mode = save_capture(self.root, "runs", {}, mode=9)
        journal = county.record_attempt(self.root, self.receipt("synthetic", county.index_url("osc")), 0, [])
        data = w.collect(self.root)
        self.assertEqual({i["capture"] for i in data["issues"]}, {mode, journal})
        with redirect_stdout(StringIO()): w.build(self.root)

    def test_inventory_distinguishes_full_evidence_and_manifest_checks(self):
        self.county(); cid = self.claim()
        seal = evidence.checkpoint(self.root, cid)
        run = demo.demo(self.root)
        data = w.collect(self.root)
        rows = {r["id"]: r for r in data["captures"]}
        self.assertEqual(rows[cid]["status"], "evidence_verified")
        self.assertEqual(rows[seal]["status"], "checkpoint_verified")
        self.assertEqual(rows[run]["status"], "manifest_verified")
        self.assertEqual(data["claims"][0]["review_gaps"]["human_review"], 1)

    def test_oversight_pdf_passage_can_be_linked_to_a_claim(self):
        self.county(); self.state(); cid = self.claim()
        eid = evidence.append(self.root, cid, dict(reference=dict(kind="oversight", capture=self.sdoc, item=0),
                              quote="Invented supplier kept supporting records.", stance="context", note="State PDF citation."))
        item = next(i for i in evidence.replay(self.root, cid)[1]["items"] if i["id"] == eid)
        self.assertEqual(item["citation"]["title"], "Invented state review")
        self.assertEqual(item["citation"]["family"], SURL)
        self.assertEqual(item["citation"]["published"], "2020-01-02")
        self.assertEqual(item["citation"]["locator"]["pdf_page"], 1)

    def test_malformed_metadata_is_reported_without_stopping_other_captures(self):
        self.county()
        raw = encode(dict(created="2020-01-01", version="synthetic", kind="runs", sources={}, options=[]))
        cid = digest(raw)[:16]
        atomic(self.root/"runs"/cid/"manifest.json", raw)
        data = w.collect(self.root)
        self.assertEqual(data["issues"][0]["capture"], cid)
        self.assertFalse(data["issues"][0]["search_blocking"])
        self.assertEqual(w.search(data, "supporting records")["total"], 1)

    def test_shared_pdf_with_ambiguous_parent_is_held_for_lineage_review(self):
        self.state()
        first = json.loads((self.root/"oversight"/self.slibrary/"manifest.json").read_bytes())["sources"]["0"]
        raw = (self.root/"objects"/first["sha256"]).read_bytes().replace(SURL.encode(), (SURL+"-second").encode())
        second = self.receipt(raw, SURL+"-second")
        library = save_capture(self.root, "oversight", {"0": first, "1": second}, mode="audits", revision=1)
        receipt = self.receipt(b"%PDF-ambiguous-test", SPDF)
        receipt.update(extracted=put(self.root, TEXT.encode()), extracted_size=len(TEXT.encode()))
        cid = save_capture(self.root, "oversight", {"0": receipt}, mode="audit_documents", library=library, revision=1)
        data = w.collect(self.root)
        self.assertTrue(any(i["capture"] == cid for i in data["issues"]))
        result = w.search(data, "supporting records", allow_partial=True)
        self.assertTrue(result["partial"])
        self.assertFalse(any(r["capture"] == cid for i in result["items"] for r in i["references"]))

    def test_all_generated_links_and_fragments_resolve(self):
        self.county(); self.state(); cid = self.claim()
        with redirect_stdout(StringIO()):
            w.build(self.root)
            for capture in (self.cindex, self.clibrary, self.cdoc):
                research_report.county_view(self.root, capture)
            for capture in (self.slibrary, self.sdoc):
                oversight_report.render(self.root, capture)
            research_report.claim_view(self.root, cid)
            w.find(self.root, "supporting records")
            w.build(self.root)
        for path in self.root.rglob("*.html"):
            markup = Markup(); markup.feed(path.read_text())
            self.assertNotIn("script", markup.tags)
            self.assertEqual(len(markup.ids), len(set(markup.ids)))
            for href in markup.links:
                parsed = urlsplit(href)
                if parsed.scheme:
                    continue
                target = path.parent/unquote(parsed.path) if parsed.path else path
                self.assertTrue(target.is_file(), (path.relative_to(self.root), href))
                if parsed.fragment:
                    other = Markup(); other.feed(target.read_text())
                    self.assertIn(parsed.fragment, other.ids)
        self.assertIn('aria-label="Workspace"', (self.root/"county"/self.cdoc/"review.html").read_text())

    def test_claim_report_uses_receipts_when_derived_source_views_are_absent(self):
        self.county(); cid = self.claim()
        with redirect_stdout(StringIO()): research_report.claim_view(self.root, cid)
        html = (self.root/"claims"/cid/"review.html").read_text()
        self.assertIn(f'../../county/{self.cdoc}/manifest.json', html)
        self.assertNotIn(f'../../county/{self.cdoc}/review.html', html)

    def test_source_markup_is_escaped_and_tables_are_keyboard_accessible(self):
        self.county(text='<script>untrusted invented content</script>\f')
        with redirect_stdout(StringIO()):
            w.build(self.root); w.find(self.root, "untrusted invented")
        html = (self.root/"workbench/search.html").read_text()
        self.assertNotIn('<script>untrusted', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertIn("form-action 'none'", html)
        html = (self.root/"index.html").read_text()
        self.assertIn('scope="col"', html)
        self.assertIn('tabindex="0"', html)
        self.assertIn("@media print", html)

    def test_cli_demo_is_separate_and_query_file_is_bounded(self):
        self.county()
        q = self.root/"query.txt"; q.write_text("supporting records")
        with redirect_stdout(StringIO()), patch.object(cli, "ROOT", self.root):
            cli.main(["workbench"])
            cli.main(["library-find", "--query-file", str(q), "--limit", "1"])
            cli.main(["--demo", "workbench"])
            cli.main(["--demo", "library-find", "--query-file", str(q)])
            self.assertEqual(json.loads((self.root/"demo/workbench/search.json").read_bytes())["total"], 0)
            q.write_text("x"*4097)
            with self.assertRaisesRegex(ValueError, "4096"):
                cli.main(["library-find", "--query-file", str(q)])

    def test_output_symlink_is_rejected(self):
        outside = self.root/"outside"; outside.mkdir()
        (self.root/"workbench").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            w.build(self.root)
        self.assertEqual(list(outside.iterdir()), [])

    def test_display_timestamps_keep_the_original_zone_and_handle_unknown_dates(self):
        value = "2020-01-02T03:04:05.123456-05:00"
        result = w.stamp(value)
        self.assertIn('datetime="'+value+'"', result)
        self.assertIn("2020-01-02 08:04:05 UTC", result)
        self.assertEqual(w.stamp("2020-01-02"), "2020-01-02")
        self.assertEqual(w.stamp(None), "—")
        self.assertEqual(w.stamp("<invalid>"), "&lt;invalid&gt;")


if __name__ == "__main__":
    unittest.main()
