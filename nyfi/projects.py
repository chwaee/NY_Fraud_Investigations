"""Bounded OGS project registers and provisional links to retained contract histories."""
from collections import Counter
from datetime import datetime
import re
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from . import VERSION, state_checks
from .oversight import label
from .oversight_sources import Page
from .rules import cents, clean, key
from .sources import NoRedirect
from .store import check_id, encode, get, load_capture, now, put, save_capture

REVISION = 1
BASE = "https://online2.ogs.ny.gov/dnc/contractorConsultant/esb/"
SOURCES = {
    "construction-awards": (BASE + "ESBContracts.asp", "Contracts Awarded"),
    "emergency-awards": (BASE + "ESBEmergencyContracts.asp", "Emergency Contracts Awarded"),
    "active-consultants": (BASE + "esbConsultantOpsActive.asp", "Consultant Active Contracts"),
}
AWARD_HEADER = ("Contract No.", "Facility", "Contractor's Name", "Award Date", "Award Amount")
CONSULTANT_HEADER = ("Title", "Consultant", "Contract", "Award Date", "Exp. Date")
DATE = r"(?:\d{1,2}/\d{1,2}/\d{4}|[A-Z][a-z]+ \d{1,2}, \d{4})"
LIMIT = 3_000_000


def date_value(value):
    for pattern in ("%m/%d/%Y", "%m/%d/%y", "%B %d, %Y"):
        try:
            return datetime.strptime(value, pattern).date().isoformat()
        except ValueError:
            pass
    raise ValueError("Unrecognized project date")


def original(root, source, receipt):
    if not isinstance(receipt, dict) or source not in SOURCES or receipt.get("url") != SOURCES[source][0]:
        raise ValueError("Project receipt does not match an approved register")
    size, retrieved = receipt.get("size"), receipt.get("retrieved")
    if type(size) is not int or not 0 <= size <= LIMIT + 1 or not isinstance(retrieved, str):
        raise ValueError("Invalid project receipt size or retrieval time")
    if datetime.fromisoformat(retrieved).tzinfo is None:
        raise ValueError("Project retrieval time requires a timezone")
    object_id = check_id(receipt["sha256"], 64)
    if (root / "objects" / object_id).stat().st_size != size:
        raise ValueError("Project response size changed")
    return get(root, object_id)


def parse(root, source, receipt):
    raw = original(root, source, receipt)
    headers, decoder = receipt.get("headers", {}), receipt.get("charset") or "utf-8"
    if not isinstance(headers, dict) or not isinstance(headers.get("Content-Type", ""), str) or not isinstance(decoder, str):
        raise ValueError("Invalid project content type or character encoding")
    content_type = headers.get("Content-Type", "").split(";", 1)[0].lower()
    if receipt.get("status") != 200 or len(raw) > LIMIT or content_type != "text/html":
        raise ValueError("Expected a bounded project HTML response")
    try:
        text = raw.decode(decoder)
    except UnicodeDecodeError:
        if decoder.lower().replace("_", "-") not in ("utf-8", "utf8"):
            raise
        decoder = "cp1252"
        text = raw.decode(decoder)
    page = Page()
    page.feed(text)
    page.close()
    visible = clean(" ".join(page.text))
    if SOURCES[source][1] not in visible:
        raise ValueError("Project register heading unavailable")
    header = CONSULTANT_HEADER if source == "active-consultants" else AWARD_HEADER
    tables = [table for table in page.tables if table and tuple(map(clean, table[0])) == header]
    if len(tables) != 1:
        raise ValueError("Expected one recognized project table")
    coverage = dict(scope="listed_active_contracts", complete_history=False)
    if source != "active-consultants":
        match = re.search(r"\bFrom (" + DATE + r") to (" + DATE + r")", visible)
        if not match:
            raise ValueError("Award register coverage dates unavailable")
        start, end = map(date_value, match.groups())
        if start > end:
            raise ValueError("Award coverage dates are reversed")
        coverage.update(scope="published_award_window", start=start, end=end)
    items, seen = [], set()
    for row_number, cells in enumerate(tables[0][1:], 2):
        if not any(clean(cell) for cell in cells):
            continue
        if len(cells) != len(header) or len(items) >= 2000:
            raise ValueError("Unexpected or oversized project table")
        fields = dict(zip(header, cells, strict=True))
        values = dict(zip(header, map(clean, cells), strict=True))
        if any(not value or len(value) > 3000 for value in values.values()):
            raise ValueError("Missing or oversized project field")
        fingerprint = tuple(values.values())
        if fingerprint in seen:
            raise ValueError("Repeated project row. Inspect source layout and revisions.")
        seen.add(fingerprint)
        consultant = source == "active-consultants"
        number = values["Contract"] if consultant else values["Contract No."]
        awarded = date_value(values["Award Date"])
        expires = date_value(values["Exp. Date"]) if consultant else None
        amount = None if consultant else cents(values["Award Amount"])
        if expires and expires < awarded:
            raise ValueError("Project expiry precedes award date")
        if not consultant and (amount is None or amount < 0 or not coverage["start"] <= awarded <= coverage["end"]):
            raise ValueError("Award amount or published period is inconsistent")
        items.append(dict(
            number=number, vendor=values["Consultant"] if consultant else values["Contractor's Name"],
            description=values["Title"] if consultant else values["Facility"],
            awarded=awarded, expires=expires, amount_cents=amount, fields=fields,
            table_row=row_number, body=encode(fields).decode(), source_sha=receipt["sha256"],
            url=receipt["url"], publisher="New York State Office of General Services", publisher_id="ogs",
        ))
    if not items:
        raise ValueError("No project rows. Empty coverage requires source review.")
    updated = re.search(r"Last Updated:\s*(\d{1,2}/\d{1,2}/\d{2,4}(?: \d{1,2}:\d{2}:\d{2} [AP]M)?)", visible)
    return dict(decoder=decoder, coverage=coverage, retrieved=receipt["retrieved"],
                source_updated=updated.group(1) if updated else None, items=items)


def fetch(root, source):
    url = SOURCES[source][0]
    request = Request(url, headers={"User-Agent": f"NYFI/{VERSION} public records research"})
    try:
        response = build_opener(NoRedirect).open(request, timeout=45)
    except HTTPError as error:
        try:
            raw = error.read(65537)
        finally:
            error.close()
        receipt = dict(url=url, status=error.code, retrieved=now(), size=len(raw),
                       sha256=put(root, raw), truncated=len(raw) > 65536, headers={})
        save_capture(root, "projects", {"page": receipt}, revision=REVISION, mode="held", source=source)
        raise
    with response:
        raw = response.read(LIMIT + 1)
        return dict(url=url, status=response.status, retrieved=now(), size=len(raw), sha256=put(root, raw),
                    charset=response.headers.get_content_charset(),
                    headers={name: response.headers[name] for name in ("Date", "Content-Type", "ETag", "Last-Modified")
                             if name in response.headers})


def capture(root, source, receipt=None):
    if source not in SOURCES:
        raise ValueError("Choose an approved OGS project register")
    receipt = fetch(root, source) if receipt is None else receipt
    original(root, source, receipt)
    try:
        parse(root, source, receipt)
    except (ValueError, UnicodeError, LookupError):
        save_capture(root, "projects", {"page": receipt}, revision=REVISION, mode="held", source=source)
        raise ValueError("Project response held for layout or format review") from None
    return save_capture(root, "projects", {"page": receipt}, revision=REVISION, mode="register", source=source)


def proposed_number(source, number):
    """Produce a number-format candidate without deriving a full ID or resolving an entity."""
    if source == "active-consultants" and re.fullmatch(r"[A-Z]{2}\d{3}", number):
        return "D0" + number
    if source in ("construction-awards", "emergency-awards") and re.fullmatch(r"[A-Z]{0,2}\d{3,5}-[A-Z]", number):
        return "D" + number.replace("-", "")
    return None


def compare(register, histories):
    rows = []
    for history_id, history in histories:
        for contract in history["items"]:
            fields = contract["detail"].get("fields", {})
            number = fields.get("Contract Number")
            candidates = []
            for item_number, project in enumerate(register["items"]):
                proposed = proposed_number(register["source"], project["number"])
                if proposed and proposed == number:
                    candidates.append(dict(
                        item=item_number, table_row=project["table_row"], number=project["number"],
                        vendor=project["vendor"], label_agrees=label(project["vendor"]) == label(fields.get("Vendor Name", "")),
                        awarded=project["awarded"], expires=project["expires"],
                    ))
            agency_agrees = key(fields.get("Agency Name", "")) == key(state_checks.OGS_UNIT)
            status = "no_number_candidate"
            if len(candidates) > 1:
                status = "multiple_number_candidates"
            elif candidates:
                if not agency_agrees:
                    status = "agency_needs_review"
                elif not candidates[0]["label_agrees"]:
                    status = "label_needs_review"
                elif contract["status"] != "aligned":
                    status = "history_needs_review"
                else:
                    status = "context_agrees"
            events = contract["detail"].get("events", [])
            rows.append(dict(
                history=history_id, full_contract=contract["contract"]["contract"], number=number,
                vendor=fields.get("Vendor Name"), agency_agrees=agency_agrees,
                history_status=contract["status"], history_issues=contract["issues"], candidates=candidates, status=status,
                original_approval=events[0]["approved"] if events else None,
                effective_start=events[0]["start"] if events else None,
            ))
    return dict(items=rows, statuses=dict(Counter(row["status"] for row in rows)))


def _histories(root, captures):
    if (not isinstance(captures, list) or not 1 <= len(captures) <= 12
            or not all(isinstance(cid, str) for cid in captures) or len(set(captures)) != len(captures)):
        raise ValueError("Choose 1–12 distinct saved contract histories")
    histories = [(cid, state_checks.replay(root, cid, allow_build=False)[1]) for cid in captures]
    if any(data["mode"] == "ogs" for _, data in histories):
        raise ValueError("Choose contract histories, not payment comparisons")
    return histories


def crossref(root, register, histories):
    if replay(root, register)[1]["mode"] != "register":
        raise ValueError("Choose a retained project register")
    _histories(root, histories)
    return save_capture(root, "projects", {}, revision=REVISION, mode="crossref", register=register, histories=histories)


def replay(root, capture_id):
    path, manifest = load_capture(root, "projects", capture_id)
    options = manifest["options"]
    if options["revision"] != REVISION:
        raise ValueError("Unknown project adapter revision")
    mode = options["mode"]
    if mode in ("register", "held"):
        if set(manifest["sources"]) != {"page"}:
            raise ValueError("Expected one project source receipt")
        receipt = manifest["sources"]["page"]
        original(root, options["source"], receipt)
        result = parse(root, options["source"], receipt) if mode == "register" else dict(items=[], status="held")
    elif mode == "crossref":
        _, register = replay(root, options["register"])
        if register["mode"] != "register":
            raise ValueError("Cross-reference parent is not a project register")
        histories = _histories(root, options["histories"])
        result = compare(register, histories)
    else:
        raise ValueError("Unsupported project capture mode")
    return path, dict(capture=path.name, created=manifest["created"], **options, **result)


def verify(root, capture_id):
    path, data = replay(root, capture_id)
    results = path / "results.json"
    if results.exists() and results.read_bytes() != encode(data):
        raise ValueError("Project results disagree with replay")
    return data
