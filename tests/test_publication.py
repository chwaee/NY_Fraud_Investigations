import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class Publication(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        src = Path(__file__).resolve().parents[1]
        shutil.copytree(src / ".githooks", self.path / ".githooks")
        shutil.copy(src / ".gitignore", self.path)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "NYFI Contributors")
        self.git("config", "user.email", "contributors" + "@nyfi.invalid")
        self.git("config", "core.hooksPath", ".githooks")

    def call(self, args, **kwargs):
        env = {"HOME": str(self.path), "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1"}
        return subprocess.run(args, cwd=self.path, env=env, capture_output=True, text=True, **kwargs)

    def git(self, *args):
        return self.call(["git", *args], check=True).stdout.strip()

    def test_forced_private_path_and_unexpected_identity(self):
        for name in ["private/results.json", "my-notes.md", ".env", ".github/workflows/unexpected.yml"]:
            self.assertEqual(self.git("check-ignore", name), name)
        secret = self.path / "private" / "note.txt"
        secret.parent.mkdir()
        secret.write_text("Invented review notes")
        self.git("add", "-f", "private/note.txt")
        result = self.call(["git", "commit", "-m", "Example"])
        self.assertIn("Unexpected path", result.stderr)
        self.git("config", "user.name", "Personal Name")
        result = self.call(["git", "commit", "-m", "Example"])
        self.assertIn("project identity", result.stderr)

    def test_pre_push_checks_older_commits_even_after_fix(self):
        readme = self.path / "README.md"
        readme.write_text("Example")
        self.git("add", "README.md")
        self.git("commit", "-m", "Initial")
        def check():
            line = "refs/heads/main " + self.git("rev-parse", "HEAD") + " refs/heads/main " + "0"*40
            return self.call([".githooks/pre-push"], input=line)
        self.assertEqual(check().returncode, 0)
        readme.write_text("invented" + "@example.invalid")
        self.git("commit", "-am", "Unsafe test", "--no-verify")
        readme.write_text("Example")
        self.git("commit", "-am", "Correction")
        self.assertIn("Possible private", check().stderr)

    def initial_commit(self):
        (self.path / "README.md").write_text("Synthetic software example")
        self.git("add", "README.md")
        self.git("commit", "-m", "Initial")
        return self.git("rev-parse", "HEAD")

    def push_check(self, object_id=None, before=None, local="refs/heads/main", remote="refs/heads/main"):
        object_id = object_id or self.git("rev-parse", "HEAD")
        before = before or "0" * len(object_id)
        return self.call([".githooks/pre-push"], input=f"{local} {object_id} {remote} {before}\n")

    def test_explicit_public_paths_are_stageable(self):
        paths = (
            "CONTRIBUTING.md", "SECURITY.md", ".github/workflows/test.yml",
            "nyfi/example.py", "tests/test_example.py", "docs/example.md",
        )
        for name in paths:
            with self.subTest(path=name):
                self.assertEqual(self.call(["git", "check-ignore", name]).returncode, 1)
                path = self.path / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("Example")
                self.git("add", name)
        self.git("commit", "-m", "Public examples")
        self.assertEqual(self.push_check().returncode, 0)
        for name in ("SECURITY.txt", ".github/notes.md", "docs/private/note.md", "nyfi/example.json"):
            with self.subTest(path=name):
                self.assertEqual(self.git("check-ignore", name), name)

    def test_invalid_text_is_rejected_without_echoing_the_content(self):
        samples = (
            (b"x" * 150_001, "large file"),
            (b"Example\x00", "binary"),
            (b"Example\xff", "UTF-8"),
            (("invented" + "@example.invalid").encode(), "Possible private"),
            (("/" + "home/" + "invented/note.txt").encode(), "Possible private"),
            (("ghp_" + "x" * 30).encode(), "Possible private"),
        )
        for data, reason in samples:
            with self.subTest(reason=reason):
                (self.path / "README.md").write_bytes(data)
                self.git("add", "README.md")
                result = self.call([sys.executable, "-I", ".githooks/guard.py", "staged"])
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertNotIn("invented", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_symlinks_and_gitlinks_are_rejected(self):
        object_id = self.initial_commit()
        readme = self.path / "README.md"
        readme.unlink()
        readme.symlink_to("outside.md")
        self.git("add", "README.md")
        result = self.call([sys.executable, "-I", ".githooks/guard.py", "staged"])
        self.assertIn("file type", result.stderr)
        self.git("reset", "--hard", "HEAD")
        self.git("update-index", "--add", "--cacheinfo", f"160000,{object_id},nyfi/example.py")
        result = self.call([sys.executable, "-I", ".githooks/guard.py", "staged"])
        self.assertIn("file type", result.stderr)

    def test_push_rejects_deletion_and_non_main_updates(self):
        self.initial_commit()
        cases = (
            ({"object_id": "0" * 40}, "branch deletion"),
            ({"local": "refs/heads/topic"}, "Only main"),
            ({"remote": "refs/heads/topic"}, "Only main"),
        )
        for options, reason in cases:
            with self.subTest(options=options):
                result = self.push_check(**options)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stderr)

    def test_push_rejects_malformed_updates_without_a_traceback(self):
        updates = ("missing fields", "main invalid main invalid", "refs/heads/main invalid refs/heads/main invalid")
        for update in updates:
            with self.subTest(update=update):
                result = self.call([".githooks/pre-push"], input=update)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("Traceback", result.stderr)
                self.assertIn("Privacy check failed", result.stderr)

    def test_push_rejects_unreviewed_commit_metadata(self):
        self.initial_commit()
        headers, message = self.git("cat-file", "commit", "HEAD").split("\n\n", 1)
        for extra in ("gpgsig invented", "gpgsig-sha256 invented", "extra-header invented"):
            with self.subTest(header=extra.split()[0]):
                content = headers + "\n" + extra + "\n\n" + message + "\n"
                object_id = self.call(["git", "hash-object", "-t", "commit", "-w", "--stdin"],
                                      input=content, check=True).stdout.strip()
                result = self.push_check(object_id=object_id)
                self.assertIn("commit metadata", result.stderr)
                self.assertNotIn("invented", result.stderr)

    def test_push_checks_messages_and_both_commit_identities(self):
        self.initial_commit()
        original = self.git("cat-file", "commit", "HEAD")
        identity = "NYFI Contributors <contributors" + "@nyfi.invalid>"
        for role in ("author", "committer", "message"):
            with self.subTest(role=role):
                if role == "message":
                    content = original.split("\n\n", 1)[0] + "\n\n" + "invented" + "@example.invalid"
                else:
                    content = original.replace(role + " " + identity, role + " Personal Name <invented" + "@example.invalid>")
                object_id = self.call(["git", "hash-object", "-t", "commit", "-w", "--stdin"],
                                      input=content, check=True).stdout.strip()
                result = self.push_check(object_id=object_id)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Possible private" if role == "message" else "public identity", result.stderr)
                self.assertNotIn("invented", result.stderr)

    def test_tree_inspection_needs_no_release_identity(self):
        self.initial_commit()
        self.git("config", "user.name", "Personal Name")
        result = self.call([sys.executable, "-I", ".githooks/guard.py", "tree", "HEAD"])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_bad_arguments_and_missing_objects_fail_cleanly(self):
        for args in ([], ["unknown"], ["tree", "missing"]):
            with self.subTest(args=args):
                result = self.call([sys.executable, "-I", ".githooks/guard.py", *args])
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Privacy check failed", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
