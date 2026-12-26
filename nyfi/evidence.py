"""Private claim records with exact citations, separate assessments and append-only corrections."""
from collections import Counter
from datetime import date
import json
import re

from . import VERSION, county, oversight, projects, state_checks, state_ledger
from .rules import clean
from .store import atomic, check_id, digest, encode, get, load_capture, now, put, save_capture

REVISION = 1
ASSESSMENTS = {
    "identity": ("unreviewed", "candidate", "confirmed", "conflict", "not_applicable"),
    "time": ("unreviewed", "aligned", "partial", "outside", "not_applicable"),
    "directness": ("unreviewed", "transaction", "program_context"),
    "independence": ("unreviewed", "independent", "shared_origin"),
}
STANCES = ("supports", "contradicts", "context")
AUTHORS = ("agent_draft", "human")


def text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"Expected non-empty text up to {limit} characters")
    return value.strip()


def create(root, record):
    if not isinstance(record, dict) or set(record) != {"statement", "entity", "period", "questions"}:
        raise ValueError("Claim requires statement, entity, period and questions")
    text(record["statement"], 3000)
    text(record["entity"], 500)
    period = record["period"]
    if (not isinstance(period, dict) or set(period) != {"start", "end"}
            or date.fromisoformat(period["start"]) > date.fromisoformat(period["end"])):
        raise ValueError("Use an ordered ISO date interval")
    if (not isinstance(record["questions"], list) or len(record["questions"]) > 20):
        raise ValueError("Use up to 20 acquisition questions")
    for q in record["questions"]:
        text(q, 1000)
    return save_capture(root, "claims", {}, revision=REVISION, **record)


def claim(root, cid):
    path, manifest = load_capture(root, "claims", cid)
    if manifest["options"]["revision"] != REVISION:
        raise ValueError("Unknown evidence method revision")
    return path, manifest


def _capital_payment_citation(root, ref, locator):
    _, data = state_checks.replay(root, ref["capture"], allow_build=False)
    if data["mode"] != "ogs" or locator >= len(data["items"]):
        raise ValueError("Choose a retained OGS payment row")
    _, manifest = load_capture(root, "state_checks", ref["capture"])
    receipt = manifest["sources"]["ogs"]
    row = data["items"][locator]["source"]
    return encode(row).decode(), dict(
        object=receipt["sha256"], extraction=None, publisher_id="ogs",
        publisher="New York State Office of General Services", family=state_checks.OGS,
        source_url=receipt["url"], locator=dict(item=locator, row_id=row["row_id"]),
        title="OGS capital payment entry", published=None, retrieved=receipt["retrieved"],
    )


def _project_citation(root, ref, locator):
    _, data = projects.replay(root, ref["capture"])
    if data["mode"] != "register" or locator >= len(data["items"]):
        raise ValueError("Choose a retained project register row")
    item = data["items"][locator]
    return item["body"], dict(
        object=item["source_sha"], extraction=None, publisher_id="ogs", publisher=item["publisher"],
        family=item["url"], source_url=item["url"],
        locator=dict(item=locator, table_row=item["table_row"]), title=projects.SOURCES[data["source"]][1],
        published=None, retrieved=data["retrieved"],
    )


def resolve(root, ref):
    if not isinstance(ref, dict) or set(ref) not in ({"kind", "capture", "item"}, {"kind", "capture", "line"}):
        raise ValueError("Use a saved capture and one item index or payment line")
    check_id(ref["capture"])
    locator = ref.get("item", ref.get("line"))
    if type(locator) is not int or not 0 <= locator <= 10000000:
        raise ValueError("Use a bounded integer citation locator")
    kind = ref["kind"]
    if kind == "payment":
        if set(ref) != {"kind", "capture", "line"} or locator < 8:
            raise ValueError("Payment citations use an original ZIP line number")
        _, manifest, conn = state_ledger.connect(root, ref["capture"], allow_build=False)
        try:
            row = conn.execute("SELECT * FROM payments WHERE line=?", (locator,)).fetchone()
            if not row:
                raise ValueError("Payment line absent from the contract-bearing index")
            row = dict(row)
        finally:
            conn.close()
        return encode(row).decode(), dict(object=manifest["sources"]["archive"]["sha256"], publisher_id="osc",
                publisher="New York State Comptroller", family=manifest["sources"]["archive"]["url"],
                locator=dict(zip_line=locator, member=manifest["options"]["stats"]["member"]),
                payment_date=row["paid"], contract=row["contract"], vendor_id=row["vendor_id"],
                source_url=manifest["sources"]["archive"]["url"], extraction=None)
    if kind == "capital_payment" and set(ref) == {"kind", "capture", "item"}:
        return _capital_payment_citation(root, ref, locator)
    if kind == "project" and set(ref) == {"kind", "capture", "item"}:
        return _project_citation(root, ref, locator)
    if set(ref) != {"kind", "capture", "item"} or kind not in ("county", "oversight"):
        raise ValueError("Use a county or oversight text item")
    _, data = county.replay(root, ref["capture"]) if kind == "county" else oversight.replay(root, ref["capture"], allow_build=False)
    try:
        item = data["items"][locator]
    except IndexError as exc:
        raise ValueError("Citation item unavailable") from exc
    if kind == "county":
        if data["mode"] not in ("reports", "documents") or not item.get("body"):
            raise ValueError("Choose a county report body or extracted page")
        object_hash, publisher = item["source_sha"], item["publisher_id"]
        family = item.get("family", item["url"])
        url = item["url"]
    else:
        if data["mode"] not in ("audits", "audit_documents"):
            raise ValueError("Choose an audit summary or extracted audit page")
        object_hash, publisher, url = item["source"], "osc", item["url"]
        family = url
        if data["mode"] == "audit_documents":
            _, manifest = oversight.validate(root, ref["capture"])
            _, library = oversight.replay(root, manifest["options"]["library"])
            parents = [i for i in library["items"] if url in i["pdfs"]]
            if len(parents) != 1:
                raise ValueError("Audit parent is ambiguous")
            parent = parents[0]
            family = parent["url"]
            item = dict(item, title=parent["title"], issued=parent["issued"])
    get(root, object_hash)
    citation = dict(object=object_hash, extraction=item.get("extracted"), publisher_id=publisher,
                    publisher=item.get("publisher", "New York State Comptroller"), family=family,
                    source_url=url, locator=dict(item=locator, pdf_page=item.get("page")),
                    published=item.get("published", item.get("issued")), title=item["title"])
    return item["body"], citation


def assessments(record, previous=None):
    if not isinstance(record, dict) or not set(record) <= set(ASSESSMENTS):
        raise ValueError("Unknown evidence assessment")
    out = dict(previous or {k: dict(status="unreviewed", reason="Not reviewed") for k in ASSESSMENTS})
    for dimension, value in record.items():
        if (not isinstance(value, dict) or set(value) != {"status", "reason"}
                or value["status"] not in ASSESSMENTS[dimension]):
            raise ValueError("Use a documented assessment status and reason")
        out[dimension] = dict(status=value["status"], reason=text(value["reason"], 2000))
    return out


def history(root, cid):
    path, _ = claim(root, cid)
    events, previous = [], None
    linked = {}
    for number, file in enumerate(sorted((path / "events").glob("*.json")), 1):
        raw = file.read_bytes()
        event = json.loads(raw)
        sha = digest(raw)
        if (file.name != f"{number:06}-{sha}.json" or event["previous"] != previous
                or event["claim"] != cid or event["authorship"] not in AUTHORS or event["stance"] not in STANCES):
            raise ValueError("Claim history integrity failure")
        assessments(event["assessments"])
        if event["type"] == "link":
            body, citation = resolve(root, event["reference"])
            normalized = clean(body)
            quote = event["quote"]
            position = normalized.find(quote)
            if position < 0 or event["citation"] != citation or event["quote_start"] != position:
                raise ValueError("Evidence citation changed or quoted passage unavailable")
            if event["occurrences"] != normalized.count(quote):
                raise ValueError("Evidence occurrence count changed")
            linked[sha[:16]] = event
        elif event["type"] == "review":
            if event["evidence"] not in linked:
                raise ValueError("Review references unknown evidence")
        else:
            raise ValueError("Unknown evidence event")
        events.append(dict(event, id=sha[:16]))
        previous = sha
    return events


def append(root, cid, record, target=None):
    path, _ = claim(root, cid)
    events = history(root, cid)
    if len(events) >= 1000:
        raise ValueError("Claim has reached the local event limit")
    common = {"stance", "note", "assessments", "authorship"}
    allowed = common if target else common | {"reference", "quote"}
    required = {"note"} if target else {"reference", "quote", "stance", "note"}
    if not isinstance(record, dict) or not required <= set(record) <= allowed:
        raise ValueError("Unexpected evidence record fields")
    existing = None
    if target:
        check_id(target)
        active = active_items(events)
        existing = next((i for i in active if i["id"] == target), None)
        if existing is None:
            raise ValueError("Unknown evidence ID")
    previous = None
    if events:
        last_event = {field: value for field, value in events[-1].items() if field != "id"}
        previous = digest(encode(last_event))
    event = dict(claim=cid, type="review" if target else "link", recorded=now(), version=VERSION,
                 previous=previous,
                 note=text(record["note"], 5000),
                 stance=record.get("stance", existing["stance"] if existing else None),
                 authorship=record.get("authorship", "agent_draft"),
                 assessments=assessments(record.get("assessments", {}), existing["assessments"] if existing else None))
    if event["stance"] not in STANCES or event["authorship"] not in AUTHORS:
        raise ValueError("Choose a documented stance and authorship")
    if target:
        event["evidence"] = target
    else:
        body, citation = resolve(root, record["reference"])
        quote = clean(text(record["quote"], 2000))
        normalized = clean(body)
        if quote not in normalized:
            raise ValueError("Quoted passage is absent from the retained item")
        event.update(reference=record["reference"], citation=citation, quote=quote,
                     quote_start=normalized.index(quote), occurrences=normalized.count(quote))
        if any(i["type"] == "link" and i["reference"] == record["reference"] and i["quote"] == quote for i in events):
            raise ValueError("This citation and quote are already linked. Append a review instead.")
    raw = encode(event)
    sha = digest(raw)
    atomic(path / "events" / f"{len(events)+1:06}-{sha}.json", raw)
    return sha[:16]


def active_items(events):
    items = {}
    for event in events:
        if event["type"] == "link":
            items[event["id"]] = dict(event)
        else:
            item = items[event["evidence"]]
            for field in ("stance", "assessments", "note", "authorship"):
                item[field] = event[field]
            item["latest_review"] = event["id"]
    return list(items.values())


def source_groups(items):
    """Join shared report families and identical original bytes, including mirrors."""
    parents = {}

    def representative(key):
        parents.setdefault(key, key)
        while parents[key] != key:
            parents[key] = parents[parents[key]]
            key = parents[key]
        return key

    for item in items:
        citation = item["citation"]
        family, object_key = ("family", citation["family"]), ("object", citation["object"])
        parents[representative(family)] = representative(object_key)
    return len({representative(k) for k in list(parents)})


def replay(root, cid):
    path, manifest = claim(root, cid)
    events = history(root, cid)
    items = active_items(events)
    stances = dict(Counter(item["stance"] for item in items))
    gaps = Counter()
    for item in items:
        if item["authorship"] != "human":
            gaps["human_review"] += 1
        for dimension, assessment in item["assessments"].items():
            if assessment["status"] in ("unreviewed", "candidate", "conflict", "partial", "outside"):
                gaps[dimension] += 1
    data = dict(claim=cid, created=manifest["created"], **manifest["options"], items=items, events=events,
                stances=stances, distinct_originals=len({item["citation"]["object"] for item in items}),
                source_families=source_groups(items),
                publishers=len({item["citation"]["publisher_id"] for item in items}), review_gaps=dict(gaps))
    return path, data


def verify(root, cid):
    path, data = replay(root, cid)
    target = path / "results.json"
    if target.exists() and target.read_bytes() != encode(data):
        raise ValueError("Claim results disagree with replay")
    return data


def checkpoint(root, cid):
    path, _ = claim(root, cid)
    history(root, cid)
    sources = {"claim": dict(sha256=put(root, (path / "manifest.json").read_bytes()))}
    for file in sorted((path / "events").glob("*.json")):
        sources[file.name] = dict(sha256=put(root, file.read_bytes()))
    return save_capture(root, "claim_checkpoints", sources, claim=cid, revision=REVISION)


def verify_checkpoint(root, capture):
    _, manifest = load_capture(root, "claim_checkpoints", capture)
    if manifest["options"]["revision"] != REVISION:
        raise ValueError("Unknown claim checkpoint revision")
    path, _ = claim(root, manifest["options"]["claim"])
    for name, meta in manifest["sources"].items():
        if name != "claim" and not re.fullmatch(r"[0-9]{6}-[a-f0-9]{64}\.json", name):
            raise ValueError("Unexpected checkpoint file")
        retained = get(root, meta["sha256"])
        target = path / "manifest.json" if name == "claim" else path / "events" / name
        if target.read_bytes() != retained:
            raise ValueError("Claim checkpoint file changed")
    return manifest["options"]["claim"]
