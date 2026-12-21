"""Local human review log and scoped, checksummed, unsent working papers."""
import json
import re
from pathlib import Path

from . import VERSION
from .rules import RULE_VERSION, RULES
from .store import atomic, check_id, digest, encode, get, now, put

STATES = ("open", "checking", "explained", "unresolved", "corroborated")


def history(root, lead_id):
    folder = root / "reviews" / check_id(lead_id)
    events = []
    previous = None
    for sequence, file in enumerate(sorted(folder.glob("*.json")), 1):
        body = file.read_bytes()
        event = json.loads(body)
        sha = digest(body)
        if (file.name != f"{sequence:06}-{sha}.json" or event["previous"] != previous
                or event["lead"] != lead_id or event["status"] not in STATES):
            raise ValueError(f"Review history integrity failure for {lead_id}")
        if event.get("document"):
            get(root, event["document"])
        previous = sha
        events.append(event)
    return events


def review(root, run_id, lead_id, status, note, document=None, origin=None):
    if status not in STATES or not note.strip():
        raise ValueError("A valid disposition and a non-empty review note are required")
    if bool(document) != bool(origin and origin.strip()):
        raise ValueError("Provide both the document and its origin, or neither")
    events = history(root, lead_id)
    previous = digest(encode(events[-1])) if events else None
    event = dict(lead=lead_id, run=run_id, recorded=now(), status=status, note=note.strip(),
                 previous=previous, origin=origin)
    if document:
        if not document.is_file() or document.stat().st_size > 50_000_000:
            raise ValueError("Provide a regular file of at most 50 MB")
        event["document"] = put(root, document.read_bytes())
    data = encode(event)
    file = f"{len(events) + 1:06}-{digest(data)}.json"
    atomic(root / "reviews" / lead_id / file, data)


def packet(root, run_path, manifest, lead, include_documents=False):
    lid = lead["id"]
    events = history(root, lid)
    rule = RULES[lead["code"]]
    meta = manifest["sources"][lead["source"]]
    pages = {item["page"] for item in lead["rows"]}
    status = events[-1]["status"] if events else "open"
    label = "SYNTHETIC TRAINING ONLY" if manifest["options"]["synthetic"] else "PRIVATE WORKING DRAFT"
    intro = f"""{label}  /  {lid}
Generated {now()} with NYFI {VERSION}, rule revision {RULE_VERSION}
Human review status: {status}

{rule.title}
Reporting body: {lead['buyer']}
Vendor label as reported: {lead['vendor']}
{'Notice date range' if lead['source'] == 'nyc' else 'Fiscal year end'}: {lead['period']}

Observation
{lead['observation']}

Selection rule
{rule.test}

Possible explanations
{rule.alternatives}

Open records question
Can the records custodian reconcile these entries using {rule.request}?

Scope and provenance
{meta['name']} | {meta['portal']}
Capture {run_path.name}, {meta['used']} rows screened from this source.
Selection capped with more rows available: {meta['truncated']}
See exhibits.json for the selected fields, exact retrieval URLs, UTC times,
page hashes and zero-based JSON array offsets. The exhibits are extracts.
The original API bodies stay in local storage. A row ID alone can change.

No conclusion about identity, intent, wrongdoing or loss follows from this screen.
Check the latest source, independent records and contrary evidence. Verify the
custodian, jurisdiction, attachments and necessary redactions before any sharing.

Human notes in chronological order (unverified)
"""
    notes = "\n\n".join(f"{e['recorded']} | {e['status']}\n{e['note']}" for e in events)
    request = f"""{label} — Edit before sending
Subject: FOIL request for procurement records

To the Records Access Officer of [confirm the records custodian],

Please provide electronic copies of {rule.request} for the following entries.
{lead['buyer']} / {lead['vendor']} / {lead['period']}
"""
    for row in lead["rows"]:
        fields = row["fields"]
        request += "  " + " | ".join(f"{key}: {fields[key]}" for key in (
            "pin", "request_id", "transaction_number", "award_date", "short_title",
            "procurement_description", "contract_amount") if fields.get(key)) + "\n"
    request += """
Please provide any reasonably segregable portions if material is withheld.
Please contact me before incurring any fees or if a narrower description is needed.

[Name and reply address]
"""
    files = {
        "summary.txt": (intro + (notes or "No human review recorded.") + "\n").encode(),
        "records-request.txt": request.encode(),
        "exhibits.json": encode(dict(run=run_path.name, lead=lid, code=lead["code"],
                                     source=meta["portal"], records=lead["rows"],
                                     pages=[p for p in meta["pages"] if p["sha256"] in pages])),
        "reviews.json": encode(dict(events=events, documents_included=include_documents)),
    }
    if include_documents:
        for e in events:
            if e.get("document"):
                files[e["document"] + ".bin"] = get(root, e["document"])
    sums = encode({name: digest(data) for name, data in files.items()})
    path = root / "packets" / lid / digest(sums)[:16]
    for name, data in files.items():
        atomic(path / name, data)
    atomic(path / "checksums.json", sums)
    verify_packet(path)
    return path


def verify_packet(path: Path):
    body = (path / "checksums.json").read_bytes()
    if digest(body)[:16] != check_id(path.name):
        raise ValueError("Packet checksum manifest changed")
    files = json.loads(body)
    if set(p.name for p in path.iterdir()) != set(files) | {"checksums.json"}:
        raise ValueError("Packet contains missing or extra files")
    for name, sha in files.items():
        p = path / name
        if (not re.fullmatch(r"[a-z0-9-]+\.[a-z]+", name)
                or p.is_symlink() or digest(p.read_bytes()) != sha):
            raise ValueError(f"Packet integrity failure in {name}")
