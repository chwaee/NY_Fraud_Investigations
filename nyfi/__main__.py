"""Run from a checkout with python3 -m nyfi."""
import argparse
import http.client
import json
import os
import sqlite3
import subprocess
import sys
from collections import Counter
from pathlib import Path

from . import (
    VERSION, cases, checks, county, demo, discovery, evidence, oversight, oversight_report,
    project_report, projects, report, research_report, sources, state_checks, state_ledger, state_report, workbench,
)
from .store import atomic, check_id, encode, get, load_capture

ROOT = Path(__file__).resolve().parent.parent / "private"
NETWORK_COMMANDS = frozenset({
    "audit-capture",
    "audit-documents",
    "audit-index",
    "county-capture",
    "county-documents",
    "county-index",
    "discover",
    "history",
    "oversight-registry",
    "oversight-wcb",
    "payments",
    "project-capture",
    "register",
    "run",
    "state-ledger",
    "state-match",
    "state-ogs",
    "tag",
})


def bounded(low, high):
    def parse(text):
        value = int(text)
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f"Choose {low} to {high}")
        return value

    return parse


def _add_procurement_commands(subs):
    subs.add_parser("demo", help="build the offline synthetic example")
    new = subs.add_parser("run", help="capture public records and build the local board")
    new.add_argument("--source", choices=["all", *sources.SOURCES], default="all")
    new.add_argument("--limit", type=bounded(1, 50000), default=5000, help="per source")
    new.add_argument("--year", type=bounded(1900, 2099), help="fiscal year end or notice year")


def _add_discovery_commands(subs):
    search = subs.add_parser("discover", help="search both public catalogs for datasets")
    search.add_argument("query", nargs="?", default="procurement")
    search.add_argument("--limit", type=bounded(1, 50), default=10, help="per portal")
    tags = subs.add_parser("tag", help="tag a saved catalog via a local chat completions server")
    tags.add_argument("--catalog", help="catalog ID, defaults to the latest")
    tags.add_argument("--model", help="model identifier served locally, or use private/model.json")
    tags.add_argument("--port", type=bounded(1, 65535), help="127.0.0.1 only, default 8080")
    tags.add_argument("--top", type=bounded(1, 25), default=5)


def _add_workspace_commands(subs):
    subs.add_parser("verify", help="verify local captures, review logs, attachments and packets")
    subs.add_parser("runs", help="list capture IDs and row counts")
    subs.add_parser("workbench", help="build offline navigation, acquisition gaps and evidence review status")
    library = subs.add_parser("library-find", help="search verified retained county and state audit text offline")
    library.add_argument("--query-file", type=Path, required=True, help="private UTF-8 literal phrase")
    library.add_argument("--kind", choices=["all", "county", "oversight"], default="all")
    library.add_argument("--limit", type=bounded(1, 200), default=50)
    library.add_argument("--offset", type=bounded(0, 10000000), default=0)
    library.add_argument("--allow-partial", action="store_true", help="explicitly omit damaged audit captures and label the search partial")


def _add_reconciliation_commands(subs):
    registry = subs.add_parser("register", help="compare saved NYC notices with Checkbook registrations")
    registry.add_argument("--run")
    registry.add_argument("--agency", required=True, help="three-digit NYC agency code")
    registry.add_argument("--year", required=True, type=bounded(2000, 2099), help="city fiscal year")
    ledger = subs.add_parser("payments", help="reconcile Checkbook spending for registered CT1 IDs")
    ledger.add_argument("--register", required=True, help="registration capture ID")
    ledger.add_argument("contracts", nargs="+")
    prior = subs.add_parser("history", help="compare state spending leads with prior filings")
    prior.add_argument("--run")
    prior.add_argument("leads", nargs="+")
    ref = subs.add_parser("reference", help="preserve a local source and show a cited observation")
    ref.add_argument("--run")
    ref.add_argument("lead")
    ref.add_argument("--document", required=True, type=Path)
    ref.add_argument("--receipt", required=True, type=Path)
    ref.add_argument("--note-file", required=True, type=Path)
    offline = subs.add_parser("reconcile", help="replay a saved comparison offline")
    offline.add_argument("capture")


def _add_state_commands(subs):
    ingest = subs.add_parser("state-ledger", help="index an OSC state agency fiscal-year payment ZIP")
    ingest.add_argument("--year", type=bounded(2012, 2099), required=True, help="starting April year")
    ingest.add_argument("--archive", type=Path, help="existing OSC export for offline import")
    ingest.add_argument("--receipt", type=Path, help="optional original acquisition receipt")
    for name, help_text in [
        ("state-index", "rebuild an OSC payment index offline"),
        ("state-find", "search local state contract IDs or inspect their payments"),
        ("state-match", "compare up to 12 direct IDs with public OSC contract histories"),
        ("state-ogs", "compare an OSC year with OGS capital project payments"),
    ]:
        action = subs.add_parser(name, help=help_text)
        action.add_argument("--ledger", required=True, help="state-ledger capture ID")
        if name == "state-find":
            action.add_argument("--query-file", type=Path, help="private UTF-8 substring of unit, payee or document")
            action.add_argument("--repeat", action="store_true", help="IDs with same-day equal amounts")
            action.add_argument("--contract", help="list payments for a full ID")
            action.add_argument("--limit", type=bounded(1, 500), default=50)
            action.add_argument("--offset", type=bounded(0, 10000000), default=0)
        if name == "state-match":
            action.add_argument("--sample", action="store_true", help="deterministic repeat and comparison groups")
            action.add_argument("contracts", nargs="*")
    state = subs.add_parser("state-replay", help="rebuild a state comparison offline")
    state.add_argument("capture")
    trace = subs.add_parser("state-trace", help="check OGS amount gaps against a complete local year")
    trace.add_argument("--ogs", required=True, help="OGS comparison capture ID")
    trace.add_argument("--ledger", required=True, help="ledger to scan, including blank contract IDs")


def _add_oversight_commands(subs):
    subs.add_parser("oversight-registry", help="capture the public OGS and full DOL lists")
    subs.add_parser("audit-index", help="capture links from two public OSC audit indexes")
    ac = subs.add_parser("audit-capture", help="retain selected OSC audit summary pages")
    ac.add_argument("--urls-file", type=Path, required=True, help="private UTF-8 file, one report URL per line")
    pdf = subs.add_parser("audit-documents", help="retain linked audit PDFs and extract local page text")
    pdf.add_argument("--library", required=True)
    match = subs.add_parser("oversight-match", help="compare a registry with a saved state ledger offline")
    match.add_argument("--registry", required=True)
    match.add_argument("--ledger", required=True)
    wcb = subs.add_parser("oversight-wcb", help="query WCB for unresolved OGS vendor labels")
    wcb.add_argument("--ogs", required=True)
    ctx = subs.add_parser("oversight-context", help="cross-reference OGS amount gaps with audits and registry names")
    ctx.add_argument("--ogs", required=True)
    ctx.add_argument("--library", required=True)
    ctx.add_argument("--registry", required=True)
    ctx.add_argument("--documents")
    ctx.add_argument("--histories", nargs="*", default=[])
    award = subs.add_parser("oversight-awards", help="compare saved original approvals with determination dates")
    award.add_argument("--match", required=True)
    award.add_argument("--histories", required=True, nargs="+")
    replay = subs.add_parser("oversight-replay", help="rebuild an oversight report offline")
    replay.add_argument("capture")
    find = subs.add_parser("audit-find", help="search literal text in a saved audit capture")
    find.add_argument("capture")
    find.add_argument("--query-file", type=Path, required=True)


def _add_county_commands(subs):
    idx = subs.add_parser("county-index", help="capture county-related OSC or Erie audit catalogs")
    idx.add_argument("--source", choices=list(county.SOURCES), default="osc")
    idx.add_argument("--pages", type=bounded(1, 8), default=1)
    collect = subs.add_parser("county-capture", help="retain selected reports from a saved county index")
    collect.add_argument("--index", required=True)
    collect.add_argument("--urls-file", type=Path, required=True)
    docs = subs.add_parser("county-documents", help="retain county PDF attachments and extract page text")
    docs.add_argument("--library", required=True)
    cr = subs.add_parser("county-crossref", help="search county pages for saved state contract names and IDs")
    cr.add_argument("--documents", required=True)
    cr.add_argument("--histories", required=True, nargs="+")
    for name in ("county-replay", "county-find"):
        action = subs.add_parser(name, help="replay or search a county audit capture offline")
        action.add_argument("capture")
        if name == "county-find":
            action.add_argument("--query-file", type=Path, required=True)


def _add_claim_commands(subs):
    create = subs.add_parser("claim-create", help="create a private statement and acquisition questions")
    create.add_argument("--record-file", type=Path, required=True)
    for name in ("claim-add", "claim-review", "claim-report", "claim-checkpoint"):
        action = subs.add_parser(name, help="link, review or inspect evidence for one private claim")
        action.add_argument("claim")
        if name == "claim-review":
            action.add_argument("evidence")
        if name in ("claim-add", "claim-review"):
            action.add_argument("--record-file", type=Path, required=True)


def _add_project_commands(subs):
    capture = subs.add_parser("project-capture", help="retain one approved public OGS project register")
    capture.add_argument("--source", choices=projects.SOURCES, required=True)
    capture.add_argument("--receipt", type=Path, help="import a retained receipt for the same approved source")
    compare = subs.add_parser("project-crossref", help="compare a saved project register with retained contract histories")
    compare.add_argument("--register", required=True)
    compare.add_argument("--histories", nargs="+", required=True)
    replay = subs.add_parser("project-replay", help="replay a saved project register or comparison offline")
    replay.add_argument("capture")


def _add_review_commands(subs):
    for name, description in [
        ("report", "rebuild the offline board and SQLite index"),
        ("review", "append a human review to a lead"),
        ("packet", "prepare a private, unsent packet for a lead"),
    ]:
        command = subs.add_parser(name, help=description)
        command.add_argument("--run", help="capture ID, defaults to latest")
        if name in {"review", "packet"}:
            command.add_argument("lead", help="lead ID from the board")
        if name == "review":
            command.add_argument("status", choices=cases.STATES)
            command.add_argument("--note-file", type=Path, required=True, help="private UTF-8 file")
            command.add_argument("--document", type=Path, help="optional supporting document")
            command.add_argument("--origin-file", type=Path, help="private file describing document origin")
        if name == "packet":
            command.add_argument("--include-documents", action="store_true",
                                 help="include copies of the original attachments")


def parser():
    cli = argparse.ArgumentParser(prog="python3 -m nyfi", description="Review public procurement data locally.")
    cli.add_argument("--version", action="version", version=VERSION)
    cli.add_argument("--demo", action="store_true", help="use the separate synthetic workspace")
    subs = cli.add_subparsers(required=True, dest="command")
    _add_procurement_commands(subs)
    _add_discovery_commands(subs)
    _add_workspace_commands(subs)
    _add_reconciliation_commands(subs)
    _add_state_commands(subs)
    _add_oversight_commands(subs)
    _add_county_commands(subs)
    _add_claim_commands(subs)
    _add_project_commands(subs)
    _add_review_commands(subs)
    return cli


def verify(root):
    count = 0
    for p in (root / "runs").glob("*/manifest.json"):
        _, m = load_capture(root, "runs", p.parent.name)
        sources.read_rows(root, m)
        count += 1
    for p in (root / "catalogs").glob("*/manifest.json"):
        _, m = load_capture(root, "catalogs", p.parent.name)
        for page in m["sources"].values():
            get(root, page["sha256"])
        count += 1
    for p in (root / "reviews").glob("*"):
        cases.history(root, p.name)
    for p in (root / "packets").glob("*/*"):
        cases.verify_packet(p)
    for p in (root / "checks").glob("*/manifest.json"):
        checks.replay(root, p.parent.name)
        count += 1
    for p in (root / "ledgers").glob("*/manifest.json"):
        state_ledger.connect(root, p.parent.name)[2].close()
        count += 1
    for p in (root / "state_checks").glob("*/manifest.json"):
        path, r = state_checks.replay(root, p.parent.name)
        saved = path / "results.json"
        if saved.exists() and saved.read_bytes() != encode(r):
            raise ValueError(f"State results differ from replay. Check {path.name} before regenerating.")
        for trace in path.glob("trace-*.json"):
            lid = check_id(trace.stem.removeprefix("trace-"))
            _, data = state_checks.trace(root, path.name, lid)
            if trace.read_bytes() != encode(data):
                raise ValueError(f"Trace differs from replay for {path.name} and {lid}")
        count += 1
    for p in (root / "oversight").glob("*/manifest.json"):
        oversight.verify(root, p.parent.name)
        count += 1
    for p in (root / "county").glob("*/manifest.json"):
        county.verify(root, p.parent.name)
        count += 1
    for p in (root / "projects").glob("*/manifest.json"):
        projects.verify(root, p.parent.name)
        count += 1
    for p in (root / "claims").glob("*/manifest.json"):
        evidence.verify(root, p.parent.name)
        count += 1
    for p in (root / "claim_checkpoints").glob("*/manifest.json"):
        evidence.verify_checkpoint(root, p.parent.name)
        count += 1
    for p in (root / "acquisitions").glob("*.json"):
        county.verify_attempt(root, p.stem)
    if not count:
        raise ValueError("No captures available to verify")
    print(f"Verified {count} capture(s) and all present review histories and packets.")


def _read_urls(path):
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _run_library_search(root, args):
    if args.query_file.stat().st_size > 4096:
        raise ValueError("Use a UTF-8 query file of at most 4096 bytes")
    return workbench.find(root, args.query_file.read_text(encoding="utf-8"), args.limit,
                          args.offset, args.kind, args.allow_partial)


def _run_claim_commands(root, args):
    cmd = args.command
    if cmd == "claim-create":
        cid = evidence.create(root, json.loads(args.record_file.read_bytes()))
    else:
        cid = args.claim
        if cmd in ("claim-add", "claim-review"):
            eid = evidence.append(root, cid, json.loads(args.record_file.read_bytes()),
                                  args.evidence if cmd == "claim-review" else None)
            print("Evidence event", eid)
        elif cmd == "claim-checkpoint":
            print("Claim checkpoint", evidence.checkpoint(root, cid))
    return research_report.claim_view(root, cid)


def _run_project_commands(root, args):
    if args.command == "project-capture":
        receipt = json.loads(args.receipt.read_bytes()) if args.receipt else None
        capture = projects.capture(root, args.source, receipt)
    elif args.command == "project-crossref":
        capture = projects.crossref(root, args.register, args.histories)
    else:
        capture = args.capture
    print("Private project context", project_report.render(root, capture))


def _run_county_commands(root, args):
    cmd = args.command
    if cmd == "county-find":
        return research_report.county_search(root, args.capture, args.query_file.read_text(encoding="utf-8").strip())
    if cmd == "county-index":
        cid = county.index(root, args.source, args.pages)
    elif cmd == "county-capture":
        cid = county.capture(root, args.index, _read_urls(args.urls_file))
    elif cmd == "county-documents":
        cid = county.documents(root, args.library)
    elif cmd == "county-crossref":
        cid = county.crossref(root, args.documents, args.histories)
    else:
        cid = args.capture
    return research_report.county_view(root, cid)


def _run_oversight_commands(root, args):
    cmd = args.command
    if cmd == "audit-find":
        return oversight_report.search(root, args.capture, args.query_file.read_text(encoding="utf-8").strip())
    if cmd == "oversight-registry":
        cid = oversight.source.registry(root)
    elif cmd == "audit-index":
        cid = oversight.audit_index(root)
    elif cmd == "audit-capture":
        cid = oversight.audit_capture(root, _read_urls(args.urls_file))
    elif cmd == "audit-documents":
        cid = oversight.audit_documents(root, args.library)
    elif cmd == "oversight-match":
        cid = oversight.registry_match(root, args.registry, args.ledger)
    elif cmd == "oversight-wcb":
        cid = oversight.wcb_capture(root, args.ogs)
    elif cmd == "oversight-context":
        cid = oversight.context_capture(root, args.library, args.registry, args.ogs, args.histories, args.documents)
    elif cmd == "oversight-awards":
        cid = oversight.award_capture(root, args.match, args.histories)
    else:
        cid = args.capture
    return oversight_report.render(root, cid)


def _run_state_commands(root, args):
    cmd = args.command
    if cmd == "state-ledger":
        lid = state_ledger.acquire(root, args.year, args.archive, args.receipt)
        return state_report.overview(root, lid)
    if cmd == "state-index":
        return state_report.overview(root, args.ledger, rebuild=True)
    if cmd == "state-find":
        query = args.query_file.read_text(encoding="utf-8").strip() if args.query_file else ""
        if args.query_file and not 1 <= len(query) <= 200:
            raise ValueError("Supply a search string of 1–200 characters")
        return state_report.search(root, args.ledger, query, args.repeat, args.contract, args.limit, args.offset)
    if cmd == "state-match":
        if args.sample and args.contracts:
            raise ValueError("Choose either --sample or explicit IDs")
        cid = state_checks.capture(root, args.ledger, args.contracts, pilot=args.sample)
        return state_report.render(root, cid)
    if cmd == "state-ogs":
        return state_report.render(root, state_checks.capture(root, args.ledger, ogs=True))
    if cmd == "state-replay":
        return state_report.render(root, args.capture)
    if cmd == "state-trace":
        path, data = state_checks.trace(root, args.ogs, args.ledger)
        target = path / f"trace-{check_id(args.ledger)}.json"
        atomic(target, encode(data), replace=True)
        print("Scanned", data["rows"], "rows ·", len(data["items"]), "amount gaps ·", target)
        return


def _run_reconciliation_commands(root, args):
    cmd = args.command
    if cmd == "register":
        return checks.render(root, checks.register(root, args.run, args.agency, args.year))
    if cmd == "payments":
        return checks.render(root, checks.payments(root, args.register, args.contracts))
    if cmd == "history":
        return checks.render(root, checks.history(root, args.run, args.leads))
    if cmd == "reference":
        return checks.render(root, checks.reference(root, args.run, args.lead, args.document,
                                                   args.receipt, args.note_file))
    if cmd == "reconcile":
        return checks.render(root, args.capture)


def _list_runs(root, args):
    for p in sorted((root / "runs").glob("*/manifest.json")):
        _, m = load_capture(root, "runs", p.parent.name)
        print(p.parent.name, m["created"], {k: v["used"] for k, v in m["sources"].items()})
    return


def _run_discovery_commands(root, args):
    cmd = args.command
    if cmd == "discover":
        capture = discovery.discover(root, args.query, args.limit)
        path, items = discovery.shortlist(root, capture)
        print("Saved", path / "shortlist.json")
    else:
        config = root / "model.json"
        settings = json.loads(config.read_bytes()) if config.exists() else {}
        if not isinstance(settings, dict) or set(settings) - {"model", "port"}:
            raise ValueError("Expected only model and port in private/model.json")
        model = args.model or settings.get("model")
        port = args.port or settings.get("port", 8080)
        if not isinstance(model, str) or not model.strip():
            raise ValueError("Set --model or configure private/model.json first")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Choose a local port from 1 through 65535")
        path, items = discovery.shortlist(root, args.catalog, model, port, args.top)
        print("Saved", path / "suggestions.json")
        items = items[:args.top]
    for item in items:
        title = "".join(c if c.isprintable() else " " for c in item["title"])
        print(f"{item['score']}/4", item.get("model_hint", ""), title, item["url"])
    return


def _run_procurement_commands(root, args):
    cmd = args.command
    if cmd == "demo":
        capture = demo.demo(root)
    elif cmd == "run":
        selected = list(sources.SOURCES) if args.source == "all" else [args.source]
        capture = sources.run(root, selected, args.limit, args.year)
    else:
        capture = args.run
    analysis = report.replay(root, capture)
    path, manifest, rows, leads, stats = analysis
    if cmd in {"packet", "review"}:
        lid = check_id(args.lead)
        lead = next((l for l in leads if l["id"] == lid), None)
        if not lead:
            raise ValueError("Lead absent from this run. Check its ID and --run.")
        if cmd == "packet":
            print("Unsent working papers", cases.packet(root, path, manifest, lead, args.include_documents))
            return
        origin = args.origin_file.read_text(encoding="utf-8") if args.origin_file else None
        cases.review(root, path.name, lid, args.status, args.note_file.read_text(encoding="utf-8"),
                     args.document, origin)
        lead["status"] = args.status
    board = report.render(root, analysis)
    print(f"Run {path.name} • {len(rows):,} records • {len(leads)} review leads")
    for s, meta in manifest["sources"].items():
        print(f"  {s}: {meta['used']:,}", "(capped sample)" if meta["truncated"] else "")
    print("Screens", dict(Counter(l["code"] for l in leads)))
    print("Private offline review", board)


def main(argv=None):
    os.umask(0o077)
    args = parser().parse_args(argv)
    cmd = args.command
    if args.demo and cmd in NETWORK_COMMANDS:
        raise ValueError("Network commands cannot run in the demo workspace")
    root = ROOT / "demo" if args.demo or cmd == "demo" else ROOT
    if root.is_symlink() or ROOT.is_symlink():
        raise ValueError("Use a private directory, not a symbolic link")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if cmd == "verify":
        return verify(root)
    if cmd == "workbench":
        return workbench.build(root)
    if cmd == "library-find":
        return _run_library_search(root, args)
    for prefix, handler in (
        ("project-", _run_project_commands),
        ("claim-", _run_claim_commands),
        ("county-", _run_county_commands),
        ("audit-", _run_oversight_commands),
        ("oversight-", _run_oversight_commands),
        ("state-", _run_state_commands),
    ):
        if cmd.startswith(prefix):
            return handler(root, args)
    if cmd in {"register", "payments", "history", "reference", "reconcile"}:
        return _run_reconciliation_commands(root, args)
    if cmd == "runs":
        return _list_runs(root, args)
    if cmd in {"discover", "tag"}:
        return _run_discovery_commands(root, args)
    return _run_procurement_commands(root, args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, sqlite3.Error, http.client.HTTPException, subprocess.SubprocessError,
            KeyError, TypeError, IndexError) as error:
        print(f"nyfi: {error}", file=sys.stderr)
        sys.exit(1)
