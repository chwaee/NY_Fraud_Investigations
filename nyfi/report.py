"""Rebuild a local SQL index and an offline review board from verified originals."""
import json
import sqlite3
import tempfile
from dataclasses import asdict
from pathlib import Path

from .cases import history
from .checks import context
from .rules import RULES, RULE_VERSION, analyze, identity
from .sources import read_rows
from .store import atomic, encode, load_capture


def replay(root, capture=None):
    path, manifest = load_capture(root, "runs", capture)
    rows = read_rows(root, manifest)
    leads, stats = analyze(rows, manifest["options"]["synthetic"])
    for item in leads:
        events = history(root, item["id"])
        item["status"] = events[-1]["status"] if events else "open"
    return path, manifest, rows, leads, stats


def index(path, rows, leads):
    # A disposable per-run index. No observations are combined across reloads.
    with tempfile.TemporaryDirectory(dir=path) as tmp:
        db = Path(tmp) / "index.sqlite3"
        conn = sqlite3.connect(db)
        try:
            with conn:
                conn.executescript("""
                    CREATE TABLE records(source, row_id, buyer, vendor, period, page, offset, fields,
                                         PRIMARY KEY(source, row_id));
                    CREATE TABLE leads(id PRIMARY KEY, code, status, observation);
                    CREATE TABLE citations(lead, source, row_id, PRIMARY KEY(lead,source,row_id));
                    CREATE INDEX parties ON records(vendor,buyer);
                """)
                conn.executemany("INSERT INTO records VALUES (?,?,?,?,?,?,?,?)", (
                    (r["source"], r["fields"]["row_id"], *identity(r["fields"]), r["page"],
                     r["offset"], json.dumps(r["fields"], ensure_ascii=False)) for r in rows))
                conn.executemany("INSERT INTO leads VALUES (?,?,?,?)", (
                    (l["id"], l["code"], l["status"], l["observation"]) for l in leads))
                conn.executemany("INSERT INTO citations VALUES (?,?,?)", (
                    (l["id"], r["source"], r["fields"]["row_id"])
                    for l in leads for r in l["rows"]))
        finally:
            conn.close()
        db.replace(path / "index.sqlite3")


def render(root, replayed):
    path, manifest, rows, leads, stats = replayed
    index(path, rows, leads)
    sources = {}
    for source, meta in manifest["sources"].items():
        dates = [identity(r["fields"])[2] for r in rows if r["source"] == source]
        dates = [d for d in dates if d]
        sources[source] = dict(meta, earliest=min(dates, default=""), latest=max(dates, default=""),
                               coverage=stats.get(source, {}))
    data = dict(run=path.name, created=manifest["created"], options=manifest["options"],
                total=len(rows), revision=RULE_VERSION, sources=sources,
                rules={k: asdict(v) for k, v in RULES.items()}, leads=leads)
    # Preserve the original machine-readable screen independently of follow-up observations.
    atomic(path / "results.json", encode(data), replace=True)
    data["checks"] = context(root, path.name, leads)
    # Source text cannot close the data block. The UI uses textContent, never innerHTML.
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    template = Path(__file__).with_name("board.html").read_text(encoding="utf-8")
    html = template.replace("{{PAYLOAD}}", payload).encode()
    atomic(path / "review.html", html, replace=True)
    atomic(root / "review.html", html, replace=True)
    return root / "review.html"
