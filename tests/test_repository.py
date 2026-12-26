import ast
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
FENCE = re.compile(r"^```.*?^```[^\n]*$", re.MULTILINE | re.DOTALL)
LINK = re.compile(r"\[[^\]\n]+\]\(([^\s)]+)\)")


def heading_ids(text):
    seen = {}
    result = set()
    for title in re.findall(r"^#{1,6}\s+(.+?)\s*#*\s*$", FENCE.sub("", text), re.MULTILINE):
        title = re.sub(r"[^\w\- ]", "", title.casefold()).replace(" ", "-")
        count = seen.get(title, 0)
        seen[title] = count + 1
        result.add(f"{title}-{count}" if count else title)
    return result


class Repository(unittest.TestCase):
    def test_python_sources_support_the_minimum_python_syntax(self):
        paths = [ROOT / "check-release", ROOT / ".githooks/guard.py"]
        paths.extend((ROOT / "nyfi").glob("*.py"))
        paths.extend((ROOT / "tests").glob("test_*.py"))
        for path in paths:
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, 11))

    def test_local_markdown_links_and_heading_targets_exist(self):
        paths = [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md")]
        for source in paths:
            text = FENCE.sub("", source.read_text(encoding="utf-8"))
            for link in LINK.findall(text):
                url = urlsplit(link)
                if url.scheme or url.netloc:
                    continue
                with self.subTest(source=source.relative_to(ROOT).as_posix(), link=link):
                    target = (source.parent / unquote(url.path)).resolve() if url.path else source
                    self.assertTrue(target.is_relative_to(ROOT), "Link leaves the public checkout")
                    self.assertTrue(target.is_file(), "Link target is missing")
                    self.assertNotIn("private", target.relative_to(ROOT).parts)
                    if url.fragment:
                        self.assertEqual(target.suffix, ".md", "Only Markdown heading links are checked")
                        self.assertIn(unquote(url.fragment), heading_ids(target.read_text(encoding="utf-8")))

    def test_heading_ids_handle_formatting_and_duplicates(self):
        self.assertEqual(heading_ids("# A `clear` title!\n## A clear title\n```md\n# Example\n```\n"),
                         {"a-clear-title", "a-clear-title-1"})


if __name__ == "__main__":
    unittest.main()
