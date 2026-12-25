from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from nyfi import html_report, state_report, workbench, workbench_report


class HtmlReport(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_escaping_and_empty_table_preserve_accessibility(self):
        self.assertEqual(html_report.esc(None), "—")
        self.assertEqual(html_report.esc(0), "0")
        html = html_report.table(["<Title>", "Value"], [("<script>example</script>", 0)])
        self.assertIn("&lt;script&gt;example&lt;/script&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertIn('scope="col"', html)
        self.assertIn('tabindex="0"', html)
        self.assertIn('colspan="2">No recorded items.', html_report.table(["A", "B"], []))

    def test_links_escape_both_the_target_and_label(self):
        html = html_report.link('example.html?x="value"&y=2', "<Example>")
        self.assertIn("&quot;value&quot;&amp;y=2", html)
        self.assertIn("&lt;Example&gt;", html)

    def test_shared_helpers_keep_existing_imports_compatible(self):
        for name in ("STYLE", "esc", "words", "table", "page"):
            self.assertIs(getattr(state_report, name), getattr(html_report, name))
        self.assertIs(workbench.link, html_report.link)
        self.assertIs(workbench.stamp, html_report.stamp)

    def test_source_reference_keeps_its_keyword_interface(self):
        reference = workbench.source_reference(
            kind="county", cid="a" * 16, n=0,
            item=dict(url="https://example.invalid/report", title="Invented report"),
        )
        self.assertEqual(reference["item"], 0)
        self.assertEqual(reference["title"], "Invented report")

    def test_html_helpers_load_without_collection_or_payment_modules(self):
        script = """
import sys
import nyfi.html_report
blocked = {'nyfi.county', 'nyfi.oversight', 'nyfi.state_checks', 'nyfi.state_ledger'}
assert not blocked.intersection(sys.modules)
"""
        subprocess.run([sys.executable, "-c", script], check=True, capture_output=True)

    def test_search_rendering_does_not_mutate_results(self):
        result = dict(query="invented phrase", searched=0, total=0, offset=0, limit=5,
                      generated="2020-01-01T00:00:00+00:00", kind="all", more=False,
                      partial=False, omitted=[], items=[])
        original = deepcopy(result)
        workbench_report.render_search(self.root, result)
        self.assertEqual(result, original)
        html = (self.root / "workbench/search.html").read_text()
        self.assertIn("No results in this page", html)
        self.assertIn("default-src 'none'", html)


if __name__ == "__main__":
    unittest.main()
