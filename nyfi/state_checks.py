"""Replayable state agency cross-checks. Never infer a contract from a name or short number."""
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
from html.parser import HTMLParser
import json
import time
from urllib.parse import parse_qs, urlencode, urlsplit
from zipfile import ZipFile

from . import sources, state_ledger as ledger
from .rules import cents, clean, key
from .store import get, load_capture, put, save_capture

REVISION = 1
OGS = "https://data.ny.gov/resource/rb9h-9fit.json"
OGS_UNIT = "General Services, Office of"
CAP = 25000


def ogs_url(year):
    params = {"$select": ":id as row_id,contractnumber,vendor,typeofservice,paymentamount,fiscalyear,quarter,county",
              "$where": f"fiscalyear = '{year}-{year+1}'", "$order": ":id", "$limit": CAP + 1}
    return OGS + "?" + urlencode(params)


def validate_ogs(rows, year):
    if not isinstance(rows, list) or len(rows) > CAP:
        raise ValueError("Unexpected or capped OGS response. No partial reconciliation.")
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or not row.get("row_id") or row["row_id"] in seen
                or row.get("fiscalyear") != f"{year}-{year+1}"):
            raise ValueError("OGS year or row identity mismatch")
        seen.add(row["row_id"])
    if rows and not any({"contractnumber", "paymentamount", "vendor", "quarter"} <= set(r) for r in rows):
        raise ValueError("OGS comparison columns unavailable")


def quarter(day):
    return (int(day[5:7]) - 4) % 12 // 3 + 1


def alternative_lines(conn, result, group, party):
    """Look for complete document splits. Never try arbitrary combinations of amounts."""
    cid, value, q = group
    rows = conn.execute("SELECT * FROM linked WHERE contract=? ORDER BY paid,line", (cid,))
    documents = defaultdict(list)
    for p in rows:
        if (quarter(p["paid"]) == int(q) and key(p["agency"]) == key(OGS_UNIT)
                and key(p["payee"]) == party and p["hold"] != "incomplete"):
            documents[p["voucher"]].append(p)
    result["quarter_lines"] = [p["line"] for doc in documents.values() for p in doc]
    splits = []
    for voucher, doc in documents.items():
        if (len(doc) < 2 or any(p["cents"] <= 0 for p in doc)
                or len({(p["vendor_id"], p["paid"]) for p in doc}) != 1
                or sum(p["cents"] for p in doc) != value):
            continue
        size = conn.execute("""SELECT count(*) FROM payments
            WHERE agency=? COLLATE NOCASE AND voucher=?""", (OGS_UNIT, voucher)).fetchone()[0]
        if size == len(doc):
            splits.append([dict(p) for p in doc])
    if splits:
        result.update(status="possible_split", documents=splits)


def compare_ogs(conn, rows, year):
    validate_ogs(rows, year)
    counts = Counter()
    out = []
    for row in rows:
        cid = clean(row.get("contractnumber"))
        value = cents(row.get("paymentamount"))
        q = row.get("quarter")
        party = key(row.get("vendor"))
        result = dict(source=row)
        out.append(result)
        if not ledger.DIRECT.fullmatch(cid) or value is None or q not in ("1", "2", "3", "4"):
            result["status"] = "unsupported_key"
            continue
        # Count on both sides before relying on a coincident amount. Never match greedily.
        group = (cid, value, q)
        counts[group] += 1
        if not party:
            result["status"] = "unsupported_key"
            continue
        if not conn.execute("SELECT 1 FROM contracts WHERE contract=?", (cid,)).fetchone():
            result["status"] = "no_direct_id"
            continue
        same = list(conn.execute("SELECT * FROM linked WHERE contract=? AND cents=? ORDER BY line", (cid, value)))
        within = [p for p in same if quarter(p["paid"]) == int(q)]
        result["amount_lines"] = [p["line"] for p in same]
        if not same:
            result["status"] = "amount_unresolved"
            alternative_lines(conn, result, group, party)
        elif not within:
            result["status"] = "different_quarter"
            alternative_lines(conn, result, group, party)
        elif len(within) > 1:
            result["status"] = "multiple_osc"
        elif within[0]["hold"]:
            result["status"] = "document_review"
        elif key(within[0]["agency"]) != key(OGS_UNIT) or key(within[0]["payee"]) != party:
            prefix = key(within[0]["agency"]) == key(OGS_UNIT) and party.startswith(key(within[0]["payee"]))
            result["status"] = "shorter_label" if prefix else "label_difference"
            result["observed"] = dict(within[0])
        else:
            result["group"] = group
            result["candidate"] = dict(within[0])
    for item in out:
        if "group" in item:
            if counts[item.pop("group")] > 1:
                item.pop("candidate")
                item["status"] = "multiple_ogs"
            else:
                item["status"] = "one_to_one"
    assigned = {i["candidate"]["line"] for i in out if "candidate" in i}
    for item in out:
        if item["status"] == "amount_unresolved":
            unused = [line for line in item["quarter_lines"] if line not in assigned]
            item["remaining_lines"] = unused
            if len(unused) == 1:
                remaining = conn.execute("SELECT * FROM linked WHERE line=?", unused).fetchone()
                item["remaining"] = dict(remaining)
                item["difference_cents"] = remaining["cents"] - cents(item["source"]["paymentamount"])
    return dict(items=out, statuses=dict(Counter(i["status"] for i in out)),
                quarters=dict(Counter(str(r.get("quarter")) for r in rows)))


class Detail(HTMLParser):
    """Read only the contract identity, summary and transaction tables in an OSC page."""
    def __init__(self):
        super().__init__()
        self.ids, self.headers, self.rows = [], [], []
        self.table = False
        self.closed = 0
        self.header = self.cell = self.row = None

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "a":
            link = urlsplit(attr.get("href") or "")
            params = parse_qs(link.query)
            if link.path == "contracttransactions.cfm" and params.get("entitytype") == ["Agency"]:
                self.ids.extend(params.get("Contract", []))
        if tag == "p" and attr.get("id") == "tranactionData":
            self.header = []
        if self.header is not None and tag == "br":
            self.header.append("\n")
        if tag == "table" and attr.get("id") == "tableData":
            self.table = True
        if self.table and tag == "tr":
            self.row = []
        if self.row is not None and tag == "td":
            self.cell = []

    def handle_data(self, data):
        if self.header is not None:
            self.header.append(clean(data))
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag == "p" and self.header is not None:
            self.headers.append("".join(self.header))
            self.header = None
        if tag == "td" and self.cell is not None:
            self.row.append(clean(" ".join(self.cell)))
            self.cell = None
        if tag == "tr":
            if self.row:
                self.rows.append(self.row)
            self.row = None
        if tag == "table" and self.table:
            self.closed += 1
            self.table = False


def dollars(text):
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    return cents(text)


def transaction(row):
    if len(row) == 6 and row[0] == "Original Contract":
        start = ledger.iso_date(row[2])
    elif len(row) == 5 and row[0] == "Amendment":
        start = None
    else:
        raise ValueError("Unknown transaction")
    return dict(start=start, end=ledger.iso_date(row[-3]) if row[-3] else None,
                approved=ledger.iso_date(row[-1]), change=dollars(row[1]), description=row[-2])


def parse_detail(data, cid):
    parser = Detail()
    parser.feed(data.decode("utf-8"))
    parser.close()
    if set(parser.ids) != {cid} or len(parser.headers) != 1:
        raise ValueError("Unconfirmed page ID or header")
    fields = {}
    for line in parser.headers[0].splitlines():
        name, _, value = line.partition(":")
        if name in fields:
            raise ValueError("Repeated contract field")
        fields[name] = clean(value)
    if not all(fields.get(n) for n in ("Vendor Name", "Agency Name", "Contract Number")):
        raise ValueError("Incomplete contract header")
    detail = dict(fields=fields, current=dollars(fields.get("Current Contract Amount", "")),
                  lifetime=dollars(fields.get("Spending to Date", "")), history=parser.rows)
    try:
        events = [transaction(row) for row in parser.rows
                  if row != ["Contract Amendment data is not currently available."]]
        events.sort(key=lambda t: t["approved"])
        if (parser.closed != 2 or not events or not events[0]["start"] or not events[0]["end"]
                or any(t["start"] or t["approved"] == events[i-1]["approved"]
                       for i, t in enumerate(events) if i)
                or any(t["end"] and t["end"] < events[0]["start"] for t in events)
                or any(t["change"] is None for t in events)
                or sum(t["change"] for t in events) != detail["current"]):
            raise ValueError("Unresolved transaction sequence")
    except ValueError:
        detail["history_review"] = True
    else:
        detail["events"] = events
    return detail


def timing(events, paid):
    if paid < events[0]["start"]:
        return "before_start"
    approved = [event for event in events if event["approved"] <= paid]
    if not approved:
        return "before_approval"
    end = next(event["end"] for event in reversed(approved) if event["end"])
    if paid > end:
        if any(t["approved"] > paid and (t["end"] or "") >= paid for t in events):
            return "later_extension"
        return "after_recorded_end"
    return "within_recorded_term"


def compare_contract(conn, cid, body):
    contract = conn.execute("SELECT * FROM contracts WHERE contract=?", (cid,)).fetchone()
    if not contract:
        raise ValueError("No direct ledger key for requested contract")
    summary = dict(contract)
    issues = []
    try:
        detail = parse_detail(body, cid)
    except ValueError:
        detail = {}
        issues.append("unconfirmed_page")
    parties = {(key(a), v, key(p)) for a, v, p in conn.execute(
        "SELECT DISTINCT agency,vendor_id,payee FROM payments WHERE contract=?", (cid,))}
    if len(parties) != 1:
        issues.append("shared_id")
    if detail:
        fields = detail["fields"]
        if key(fields["Vendor Name"]) != key(summary["payee"]):
            issues.append("payee_difference")
        if key(fields["Agency Name"]) != key(summary["agency"]):
            issues.append("agency_difference")
        if detail.get("history_review"):
            issues.append("history_review")
    status = "review" if issues else "aligned"
    repeats = [dict(r) for r in conn.execute("SELECT * FROM repeats WHERE contract=? ORDER BY paid,cents", (cid,))]
    group = {(r["paid"], r["cents"], r["agency"], r["vendor_id"], r["payee"]) for r in repeats}
    counts, held, lines = Counter(), Counter(), []
    for row in conn.execute("SELECT * FROM linked WHERE contract=? ORDER BY paid,line", (cid,)):
        p = dict(row)
        if p["hold"]:
            held[p["hold"]] += 1
        p["timing"] = timing(detail["events"], p["paid"]) if not issues and not p["hold"] else "unassessed"
        p["repeat"] = (p["paid"], p["cents"], p["agency"], p["vendor_id"], p["payee"]) in group
        counts[p["timing"]] += 1
        lines.append(p)
    return dict(contract=summary, detail=detail, status=status, issues=issues,
                timing=dict(counts), held=dict(held), repeats=repeats, payments=lines)


def sample(conn, repeated=8, controls=4):
    rows = sorted(conn.execute("""
        SELECT contract,agency,EXISTS(SELECT 1 FROM repeats r WHERE r.contract=c.contract)
        FROM contracts c WHERE rows BETWEEN 4 AND 70 AND vendors=1 AND labels=1 AND agencies=1
        AND documents=rows AND incomplete=0 AND credits=0"""),
        key=lambda row: sha256(row[0].encode()).digest())
    chosen, seen = [], set()
    for target, count in ((1, repeated), (0, controls)):
        for cid, agency, flag in rows:
            if count and flag == target and key(agency) not in seen:
                chosen.append(cid)
                seen.add(key(agency))
                count -= 1
    return chosen


def capture(root, lid, ids=None, pilot=False, ogs=False):
    path, m, conn = ledger.connect(root, lid)
    year = m["options"]["year"]
    with closing(conn):
        if ogs:
            rows, receipt = sources.fetch(root, ogs_url(year))
            validate_ogs(rows, year)
            pages = {"ogs": receipt}
        else:
            selected = sample(conn) if pilot else ids
            if not selected or len(selected) > 12 or len(set(selected)) != len(selected):
                raise ValueError("Choose 1–12 distinct contract IDs or use --sample")
            for cid in selected:
                if not ledger.DIRECT.fullmatch(cid) or not conn.execute(
                        "SELECT 1 FROM contracts WHERE contract=?", (cid,)).fetchone():
                    raise ValueError("Only full direct IDs present in this ledger may be requested")
            pages = {}
            for i, cid in enumerate(selected):
                if i:
                    time.sleep(2)
                body, receipt = ledger.fetch(ledger.DETAIL + cid)
                pages[cid] = dict(receipt, sha256=put(root, body))
    return save_capture(root, "state_checks", pages, ledger=path.name, revision=REVISION,
                        mode="ogs" if ogs else "sample" if pilot else "selected")


def replay(root, capture_id, *, allow_build=True):
    path, m = load_capture(root, "state_checks", capture_id)
    options = m["options"]
    if options["revision"] != REVISION:
        raise ValueError("Unknown state matching revision")
    _, source, conn = ledger.connect(root, options["ledger"], allow_build=allow_build)
    year = source["options"]["year"]
    pages = m["sources"]
    with closing(conn):
        if options["mode"] == "ogs":
            if set(pages) != {"ogs"} or pages["ogs"]["url"] != ogs_url(year):
                raise ValueError("Wrong OGS source")
            results = compare_ogs(conn, json.loads(get(root, pages["ogs"]["sha256"])), year)
        else:
            if options["mode"] == "sample" and set(sample(conn)) != set(pages):
                raise ValueError("Sample selection changed")
            items = []
            for cid, meta in pages.items():
                if not ledger.DIRECT.fullmatch(cid) or meta["url"] != ledger.DETAIL + cid:
                    raise ValueError("Contract and receipt disagree")
                items.append(compare_contract(conn, cid, get(root, meta["sha256"])))
            results = dict(items=items, statuses=dict(Counter(i["status"] for i in items)))
    return path, dict(capture=path.name, **options, **source["options"], **results)


def trace(root, capture_id, lid):
    """Find alternative references for OGS amount gaps without assigning additional payments."""
    path, r = replay(root, capture_id)
    if r["mode"] != "ogs":
        raise ValueError("Trace needs an OGS comparison")
    targets = defaultdict(list)
    output = {}
    _, _, conn = ledger.connect(root, r["ledger"])
    with closing(conn):
        for i in r["items"]:
            if i["status"] != "amount_unresolved":
                continue
            source = i["source"]
            row_id, cid = source["row_id"], clean(source["contractnumber"])
            vendors = list(conn.execute("SELECT DISTINCT vendor_id FROM payments WHERE contract=?", (cid,)))
            if len(vendors) != 1 or not vendors[0][0]:
                output[row_id] = dict(status="ambiguous_vendor")
                continue
            targets[vendors[0][0].encode()].append((row_id, cid.encode(), cents(source["paymentamount"])))
            output[row_id] = dict(status="searched", count=0, lines=[])
    _, m = load_capture(root, "ledgers", lid)
    stats = m["options"]["stats"]
    archive = ledger.archive_path(root, m["sources"]["archive"])
    with ZipFile(archive) as z, z.open(stats["member"]) as f:
        count = 0
        for n, raw in enumerate(iter(lambda: f.readline(65537), b""), 1):
            if n <= 7:
                continue
            count += 1
            vendor = raw[1:].partition(b'"\t"')[0].strip()
            if vendor not in targets:
                continue
            fields = ledger.record_fields(raw, n)
            amount = ledger.amount(fields[5].decode().strip())
            ref = fields[7].strip()
            kind = ledger.classify(ref.decode())
            for row_id, contract, expected in targets[vendor]:
                mentions = contract in ref and kind != "direct"
                if amount == expected or mentions:
                    item = output[row_id]
                    item["count"] += 1
                    if len(item["lines"]) < 50:
                        item["lines"].append(dict(line=n, kind=kind, amount_agrees=amount == expected,
                                                  mentions_contract=mentions))
    if count != stats["rows"]:
        raise ValueError("Trace row count disagrees with the original ledger")
    return path, dict(revision=REVISION, comparison=capture_id, ledger=lid, rows=count, items=output)
