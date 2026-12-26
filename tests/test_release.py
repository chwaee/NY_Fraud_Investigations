from contextlib import redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch


RELEASE = runpy.run_path(str(Path(__file__).resolve().parents[1] / "check-release"))


def archive_bytes(entries):
    output = BytesIO()
    with tarfile.open(fileobj=output, mode="w") as archive:
        for name, data, kind, mode in entries:
            member = tarfile.TarInfo(name)
            member.type = kind
            member.mode = mode
            member.size = len(data) if kind == tarfile.REGTYPE else 0
            member.linkname = "outside.md" if kind in (tarfile.SYMTYPE, tarfile.LNKTYPE) else ""
            archive.addfile(member, BytesIO(data) if member.isfile() else None)
    return output.getvalue()


class Release(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archive = self.root / "snapshot.tar"
        self.checkout = self.root / "checkout"
        self.checkout.mkdir()

    def extract(self, entries):
        self.archive.write_bytes(archive_bytes(entries))
        RELEASE["extract_snapshot"](self.archive, self.checkout)

    def test_regular_files_preserve_contents_and_executable_status(self):
        self.extract([
            ("nyfi/", b"", tarfile.DIRTYPE, 0o755),
            ("nyfi/demo.py", b"# Synthetic example\n", tarfile.REGTYPE, 0o664),
            ("nyfi-mcp", b"#!/bin/sh\n", tarfile.REGTYPE, 0o775),
        ])
        self.assertEqual((self.checkout / "nyfi/demo.py").read_bytes(), b"# Synthetic example\n")
        self.assertEqual((self.checkout / "nyfi/demo.py").stat().st_mode & 0o777, 0o644)
        self.assertEqual((self.checkout / "nyfi-mcp").stat().st_mode & 0o777, 0o755)

    def test_private_and_noncanonical_paths_are_rejected(self):
        names = (
            "../outside.md", "/outside.md", "nyfi/../README.md", "nyfi/./demo.py",
            "nyfi//demo.py", "nyfi\\demo.py", "private/note.txt", "nyfi/private/note.txt", ".git/config",
        )
        for name in names:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "archive path"):
                self.extract([(name, b"Example", tarfile.REGTYPE, 0o644)])
        self.assertEqual(list(self.checkout.iterdir()), [])
        self.assertFalse((self.root / "outside.md").exists())

    def test_links_special_files_and_large_files_are_rejected(self):
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE, tarfile.CHRTYPE):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "file type or size"):
                self.extract([("README.md", b"", kind, 0o644)])
        with self.assertRaisesRegex(ValueError, "file type or size"):
            self.extract([("README.md", b"x" * 150_001, tarfile.REGTYPE, 0o644)])
        self.assertEqual(list(self.checkout.iterdir()), [])

    def test_duplicate_paths_cannot_overwrite_an_exported_file(self):
        with self.assertRaisesRegex(ValueError, "archive path"):
            self.extract([
                ("README.md", b"First", tarfile.REGTYPE, 0o644),
                ("README.md", b"Second", tarfile.REGTYPE, 0o644),
            ])
        self.assertEqual((self.checkout / "README.md").read_bytes(), b"First")

    def run_check(self, failure=None):
        calls = []
        snapshot = archive_bytes([("README.md", b"Example", tarfile.REGTYPE, 0o644)])

        def run(args, **kwargs):
            calls.append((args, kwargs))
            if len(calls) == failure:
                raise subprocess.CalledProcessError(1, args)
            if args[:2] == ["git", "archive"]:
                kwargs["stdout"].write(snapshot)

        with patch.object(subprocess, "run", side_effect=run), redirect_stdout(StringIO()):
            if failure:
                with self.assertRaises(subprocess.CalledProcessError):
                    RELEASE["check"]()
            else:
                RELEASE["check"]()
        return calls

    def test_committed_tree_is_inspected_before_the_snapshot_is_run(self):
        calls = self.run_check()
        self.assertEqual(calls[0][0], [sys.executable, "-I", ".githooks/guard.py", "tree", "HEAD"])
        self.assertEqual(calls[1][0], ["git", "archive", "--format=tar", "HEAD"])
        for (_, args), (command, options) in zip(RELEASE["CHECKS"], calls[2:], strict=True):
            self.assertEqual(command, [sys.executable, "-E", "-s", "-B", "-m", *args])
            self.assertTrue(options["check"])
            self.assertNotEqual(options["cwd"], calls[0][1]["cwd"])
            self.assertFalse(options["cwd"].exists())

    def test_failed_public_tree_check_prevents_export_and_execution(self):
        self.assertEqual(len(self.run_check(failure=1)), 1)

    def test_failed_validation_removes_the_disposable_snapshot(self):
        calls = self.run_check(failure=3)
        self.assertEqual(len(calls), 3)
        self.assertFalse(calls[-1][1]["cwd"].exists())


if __name__ == "__main__":
    unittest.main()
