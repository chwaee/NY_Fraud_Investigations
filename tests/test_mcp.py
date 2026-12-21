import json
import tempfile
import unittest
from io import BytesIO, StringIO
from pathlib import Path

from nyfi import cases, demo, mcp, report


class LocalTools(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run = demo.demo(self.root)

    def call(self, name, **args):
        req = dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name=name, arguments=args))
        return mcp.respond(self.root, req)["result"]

    def test_session_and_discovery(self):
        requests = [
            dict(jsonrpc="2.0", id=1, method="initialize", params=dict(protocolVersion="2025-11-25")),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(jsonrpc="2.0", id=2, method="tools/list"),
            dict(jsonrpc="2.0", id=3, method="server/discover",
                 params={"_meta": {"io.modelcontextprotocol/protocolVersion": mcp.CURRENT}})]
        stream = BytesIO(b"bad json\n" + b"\n".join(json.dumps(r).encode() for r in requests))
        out = StringIO()
        mcp.serve(self.root, stream, out)
        replies = list(map(json.loads, out.getvalue().splitlines()))
        self.assertEqual(len(replies), 4)
        self.assertEqual(replies[0]["error"]["code"], -32700)
        self.assertEqual(replies[1]["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(len(replies[2]["result"]["tools"]), 4)
        self.assertIn(mcp.CURRENT, replies[3]["result"]["supportedVersions"])

    def test_read_only_and_limited_scope(self):
        lead = report.replay(self.root)[3][0]
        cases.review(self.root, self.run, lead["id"], "checking", "Never return this note")
        before = {p: p.stat().st_mtime_ns for p in self.root.rglob("*")}
        self.assertEqual(mcp.execute(self.root, "nyfi_runs", {})["total"], 1)
        matches = mcp.execute(self.root, "nyfi_search", dict(run=self.run, text="lighting"))
        self.assertEqual(matches["items"][0]["id"], lead["id"])
        res = self.call("nyfi_lead", run=self.run, lead=lead["id"], limit=1, offset=1)
        self.assertFalse(res["isError"])
        self.assertNotIn("Never return this note", str(res))
        data = json.loads(res["content"][0]["text"])
        self.assertEqual(len(data["rows"]["items"]), 1)
        self.assertEqual(data["rows"]["total"], 2)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.root.rglob("*")})

    def test_reject_unexpected_tools_paths_and_types(self):
        for args in (dict(run="../private"), dict(run=self.run, path="note.txt"),
                     dict(run=self.run, limit=True), dict(run=self.run, limit=11)):
            self.assertTrue(self.call("nyfi_search", **args)["isError"])
        self.assertTrue(self.call("packet", run=self.run)["isError"])
        self.assertTrue(self.call("nyfi_verify", run="a"*16)["isError"])
        self.assertNotIn(str(self.root), str(self.call("nyfi_verify", run="a"*16)))
