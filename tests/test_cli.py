from argparse import ArgumentTypeError, Namespace, _SubParsersAction
from contextlib import ExitStack, redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from nyfi import __main__ as cli


class CommandLine(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "private"

    def commands(self):
        parser = cli.parser()
        return next(action.choices for action in parser._actions if isinstance(action, _SubParsersAction))

    def test_every_command_routes_to_its_workflow(self):
        workflows = {
            "demo": "_run_procurement_commands", "run": "_run_procurement_commands",
            "report": "_run_procurement_commands", "review": "_run_procurement_commands",
            "packet": "_run_procurement_commands", "runs": "_list_runs",
            "discover": "_run_discovery_commands", "tag": "_run_discovery_commands",
            "register": "_run_reconciliation_commands", "payments": "_run_reconciliation_commands",
            "history": "_run_reconciliation_commands", "reference": "_run_reconciliation_commands",
            "reconcile": "_run_reconciliation_commands", "library-find": "_run_library_search",
        }
        prefixes = {
            "project-": "_run_project_commands", "claim-": "_run_claim_commands", "county-": "_run_county_commands",
            "state-": "_run_state_commands", "audit-": "_run_oversight_commands",
            "oversight-": "_run_oversight_commands",
        }
        for command in self.commands():
            with self.subTest(command=command), ExitStack() as stack:
                args = Namespace(command=command, demo=False)
                parser = stack.enter_context(patch.object(cli, "parser"))
                parser.return_value.parse_args.return_value = args
                stack.enter_context(patch.object(cli, "ROOT", self.root))
                if command == "verify":
                    target = stack.enter_context(patch.object(cli, "verify", return_value="done"))
                elif command == "workbench":
                    target = stack.enter_context(patch.object(cli.workbench, "build", return_value="done"))
                else:
                    name = workflows.get(command)
                    if name is None:
                        name = next(handler for prefix, handler in prefixes.items() if command.startswith(prefix))
                    target = stack.enter_context(patch.object(cli, name, return_value="done"))
                self.assertEqual(cli.main([]), "done")
                root = self.root / "demo" if command == "demo" else self.root
                if command in ("verify", "workbench"):
                    target.assert_called_once_with(root)
                else:
                    target.assert_called_once_with(root, args)

    def test_demo_denies_network_commands_before_creating_a_workspace(self):
        expected = {
            "project-capture", "run", "discover", "tag", "register", "payments", "history", "state-ledger",
            "state-match", "state-ogs", "oversight-registry", "audit-index", "audit-capture",
            "audit-documents", "oversight-wcb", "county-index", "county-capture", "county-documents",
        }
        self.assertEqual(cli.NETWORK_COMMANDS, expected)
        for command in expected:
            with self.subTest(command=command), patch.object(cli, "ROOT", self.root), patch.object(cli, "parser") as parser:
                parser.return_value.parse_args.return_value = Namespace(command=command, demo=True)
                with self.assertRaisesRegex(ValueError, "Network commands"):
                    cli.main([])
                self.assertFalse(self.root.exists())

    def test_help_is_available_for_every_command(self):
        for command in self.commands():
            with self.subTest(command=command), redirect_stdout(StringIO()) as output:
                with self.assertRaises(SystemExit) as result:
                    cli.parser().parse_args([command, "--help"])
                self.assertEqual(result.exception.code, 0)
                self.assertIn("usage:", output.getvalue())

    def test_url_selection_retains_order_and_duplicate_entries_for_validation(self):
        self.root.mkdir()
        path = self.root / "urls.txt"
        path.write_text("  https://example.invalid/first  \n\nhttps://example.invalid/second\n https://example.invalid/first\n")
        self.assertEqual(cli._read_urls(path), [
            "https://example.invalid/first", "https://example.invalid/second", "https://example.invalid/first",
        ])

    def test_numeric_boundaries_remain_inclusive(self):
        parse = cli.bounded(1, 10)
        self.assertEqual(parse("1"), 1)
        self.assertEqual(parse("10"), 10)
        for value in ("0", "11"):
            with self.assertRaisesRegex(ArgumentTypeError, "Choose 1 to 10"):
                parse(value)


if __name__ == "__main__":
    unittest.main()
