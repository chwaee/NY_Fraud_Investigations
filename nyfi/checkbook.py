"""Bounded NYC Comptroller queries and conservative two-stage reconciliation."""
from collections import Counter, defaultdict
from datetime import date
import re
from urllib.request import Request, build_opener
from xml.etree import ElementTree as ET

from . import VERSION
from .rules import cents, key
from .sources import NoRedirect
from .store import now, put

API = "https://www.checkbooknyc.com/api"
CAP = 999
COLUMNS = {
    "Contracts": ("prime_contract_id prime_contract_pin prime_contract_apt_pin prime_vendor "
                  "prime_contract_purpose prime_contract_current_amount prime_contract_original_amount "
                  "prime_vendor_spent_to_date prime_contract_start_date prime_contract_end_date "
                  "prime_contract_registration_date prime_contracting_agency prime_contract_version sub_vendor"),
    "Spending": ("agency fiscal_year document_id payee_name check_amount contract_id issue_date "
                 "spending_category sub_vendor associated_prime_vendor department expense_category "
                 "budget_code capital_project"),
}


def request(kind, **filters):
    if kind == "Contracts":
        if (not re.fullmatch(r"[0-9]{3}", filters["agency"])
                or not re.fullmatch(r"20[0-9]{2}", str(filters["year"]))):
            raise ValueError("Use a three-digit city agency code and four-digit fiscal year")
        values = dict(status="registered", category="expense",
                      fiscal_year=filters["year"], agency_code=filters["agency"])
    elif kind == "Spending" and re.fullmatch(r"CT1[0-9]{3}[A-Z0-9]{1,26}", filters["contract"]):
        values = {"contract_id": filters["contract"]}
    else:
        raise ValueError("Unsupported contract ID or query type")
    criteria = "".join(f"<criteria><name>{k}</name><type>value</type><value>{v}</value></criteria>"
                       for k, v in values.items())
    columns = "".join(f"<column>{c}</column>" for c in COLUMNS[kind].split())
    return (f"<request><type_of_data>{kind}</type_of_data><records_from>1</records_from>"
            f"<max_records>{CAP}</max_records><search_criteria>{criteria}</search_criteria>"
            f"<response_columns>{columns}</response_columns></request>")


def parse(body, query):
    # Check the server's echo as well as the count. A partial response cannot reconcile.
    if b"<!" in body or b"\x00" in body:
        raise ValueError("Unsupported XML declarations or encoding")
    try:
        root = ET.fromstring(body.decode("utf-8"))
    except ET.ParseError as exc:
        raise ValueError("Invalid Checkbook XML") from exc
    if root.tag != "response" or root.findtext("status/result") != "success":
        raise ValueError("Checkbook did not report success")
    echo = root.find("request_criteria/request")
    if echo is None or ET.canonicalize(ET.tostring(echo), strip_text=True) != ET.canonicalize(query, strip_text=True):
        raise ValueError("Checkbook query echo does not match request")
    kind = echo.findtext("type_of_data")
    container = "contract_transactions" if kind == "Contracts" else "spending_transactions"
    rows = root.findall(f"result_records/{container}/transaction")
    count = root.findtext("result_records/record_count", "")
    if not count.isdecimal() or int(count) != len(rows) or len(rows) >= CAP:
        raise ValueError("Incomplete or capped Checkbook response")
    result = []
    for offset, row in enumerate(rows):
        fields = {col.tag: (col.text or "").strip() for col in row}
        if len(fields) != len(row) or not set(COLUMNS[kind].split()) <= fields.keys():
            raise ValueError("Checkbook response columns changed")
        result.append(dict(fields, offset=offset))
    return result


def collect(root, query):
    req = Request(API, data=query.encode(), headers={"Content-Type": "application/xml",
                                                    "User-Agent": f"NYFI/{VERSION} public records research"})
    with build_opener(NoRedirect).open(req, timeout=60) as response:
        body = response.read(16_000_001)
        if (len(body) > 16_000_000 or response.status != 200
                or response.headers.get_content_type() not in {"application/xml", "text/xml"}):
            raise ValueError("Expected a bounded Checkbook XML response")
        parse(body, query)
        return dict(url=API, request=query, retrieved=now(), status=response.status, size=len(body),
                    headers={k: response.headers[k] for k in ("Date", "Content-Type", "Last-Modified")
                             if k in response.headers}, sha256=put(root, body))


def day(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def contracts(rows, agency):
    """Only a unique CT1 prime record is eligible. Never add subcontracts or versions."""
    groups = defaultdict(list)
    skips = Counter()
    for row in rows:
        cid = row["prime_contract_id"]
        if row["sub_vendor"] != "-":
            skips["sub_or_unknown"] += 1
        elif not re.fullmatch(r"CT1" + re.escape(agency) + r"[A-Z0-9]{1,26}", cid):
            skips["other_document"] += 1
        else:
            groups[cid].append(row)
    valid = {}
    for cid, group in groups.items():
        if len(group) != 1:
            skips["nonunique_prime"] += len(group)
            continue
        row = group[0]
        start, end = day(row["prime_contract_start_date"]), day(row["prime_contract_end_date"])
        if (not key(row["prime_vendor"]) or not key(row["prime_contracting_agency"])
                or not day(row["prime_contract_registration_date"]) or not start or not end
                or start > end or not row["prime_contract_version"].isdigit()):
            skips["incomplete_prime"] += 1
            continue
        valid[cid] = row
    return valid, dict(skips)


def compare_notice(notice, registry):
    """Return candidates, never authorize an automatic join on vendor or PIN alone."""
    matches, alternatives = [], []
    amount, published = cents(notice.get("contract_amount")), day(notice.get("start_date", "")[:10])
    pin = key(notice.get("pin"))
    if not published or not amount or amount < 0 or pin in {"", "na", "n/a", "none", "0", "-"}:
        return dict(status="insufficient", candidates=[])
    for cid, contract in registry.items():
        buyer = key(contract["prime_contracting_agency"])
        if key(notice.get("agency_name")) not in {buyer, buyer.removeprefix("department of ")}:
            continue
        if key(notice.get("vendor_name")) != key(contract["prime_vendor"]):
            continue
        days = (published - day(contract["prime_contract_registration_date"])).days
        original = cents(contract["prime_contract_original_amount"])
        if not 0 <= days <= 90 or not original or original < 0:
            continue
        if original == amount:
            basis = "exact"
        elif amount % 100 == 0 and (original + 50) // 100 * 100 == amount:
            basis = "whole_dollar"
        else:
            continue
        same_pin = pin == key(contract["prime_contract_pin"])
        target = matches if same_pin else alternatives
        target.append(dict(contract=cid, pin_agrees=same_pin, amount_basis=basis, lag_days=days))
    if len(matches) == 1:
        status = "aligned"
    elif len(matches) > 1 or len(alternatives) > 1:
        status = "ambiguous"
    elif alternatives:
        status = "pin_conflict"
    else:
        status = "unmatched"
    return dict(status=status, candidates=matches or alternatives)


def reconcile(contract, rows):
    """Reconcile prime spending by contract, preserving credits and document splits."""
    accepted, held = [], []
    # Document IDs can be shared by several distribution lines. The API projection
    # has no reliable line key. Quarantine indistinguishable lines, including both copies.
    def signature(row):
        return (key(row["document_id"]), row["issue_date"], cents(row["check_amount"]),
                key(row["payee_name"]), row["contract_id"], key(row["agency"]),
                *(key(row.get(k)) for k in ("department", "expense_category", "budget_code", "capital_project")))

    repeats = Counter(signature(row) for row in rows)
    for row in rows:
        errors = []
        issued, amount = day(row["issue_date"]), cents(row["check_amount"])
        if row["contract_id"] != contract["prime_contract_id"]:
            errors.append("contract_id")
        if key(row["agency"]) != key(contract["prime_contracting_agency"]):
            errors.append("agency")
        if key(row["payee_name"]) != key(contract["prime_vendor"]):
            errors.append("payee")
        if row["sub_vendor"] != "No" or row["spending_category"] != "Contracts":
            errors.append("nonprime_or_other_category")
        if amount is None or key(row["document_id"]) in {"", "-", "n/a", "none"} or not issued:
            errors.append("missing_payment_detail")
        if repeats[signature(row)] > 1:
            errors.append("indistinguishable_lines")
        if errors:
            held.append(dict(row, reasons=errors))
        else:
            accepted.append(dict(row, cents=amount,
                                 outside_term=not (day(contract["prime_contract_start_date"])
                                                   <= issued <= day(contract["prime_contract_end_date"]))))
    net = sum(r["cents"] for r in accepted)
    expected = cents(contract["prime_vendor_spent_to_date"])
    if held or expected is None:
        status = "review"
    elif net != expected:
        status = "difference"
    elif not accepted:
        status = "no_rows"
    else:
        status = "balanced"
    raw = [cents(r["check_amount"]) for r in rows]
    return dict(status=status, accepted=accepted, held=held, accepted_cents=net,
                raw_cents=None if None in raw else sum(raw),
                reported_cents=expected, difference_cents=None if expected is None or held else net - expected,
                documents=len({r["document_id"] for r in accepted}))
