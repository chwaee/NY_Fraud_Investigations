import os
from pathlib import Path
import shutil
import subprocess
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
