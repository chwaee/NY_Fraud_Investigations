"""Conservative, deterministic screens. All arithmetic is in integer cents."""
import re
from collections import defaultdict
from dataclasses import dataclass

from .store import digest, encode

RULE_VERSION = 1


@dataclass(frozen=True)
class Rule:
    title: str
    test: str
    alternatives: str
    request: str


RULES = {
    "total": Rule(
        "Spending above contract value",
        "Positive reported spending exceeds the positive contract value by at least "
        "10% and $10,000. Use cumulative spending when available, otherwise fiscal-year spending.",
        "An amendment, cost escalation, a misreported unit or an outdated contract value could explain the gap.",
        "the signed contract, amendments, change orders and payment ledger through fiscal year end"),
    "market": Rule(
        "Market value needs context",
        "Noncompetitive procurement with fiscal-year spending at least 25% and $10,000 "
        "above positive reported fair market value and no explanation in the extract.",
        "The estimate may cover a different quantity or period. The publisher may omit an explanation held by the authority.",
        "the market estimate with units and scope, award justification, amendments and itemized invoices"),
    "bids": Rule(
        "Repeated single-bid records",
        "At least three distinct transaction numbers under competitive awards each show one bid "
        "for the same authority, vendor label and fiscal year end.",
        "Numbers can denote invoices under one award. A specialized market or limited supplier capacity can restrict responses.",
        "the transaction-to-contract crosswalk, solicitation notices, bid tabs and award determinations"),
    "notice": Rule(
        "Different amounts for one PIN",
        "Distinct NYC notice IDs share an agency, vendor label and procurement identification "
        "number (PIN), with at least two different positive award amounts.",
        "Corrections, lots, options or renewals may reuse a PIN. Notices do not establish payment.",
        "the original notices, corrections, lot breakdown, signed award and renewal schedule"),
}


def cents(value):
    text = str(value).strip()
    match = re.fullmatch(r"(-?)\$?([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.([0-9]{1,2})0*)?", text)
    if not match:
        return None
    sign, whole, fraction = match.groups()
    result = int(whole.replace(",", "")) * 100 + int((fraction or "").ljust(2, "0"))
    return -result if sign else result


def money(value):
    return f"${value // 100:,}.{value % 100:02d}"


def clean(label):
    return " ".join(str(label or "").split())


def key(label):
    return clean(label).casefold()


def identity(fields):
    return (clean(fields.get("agency_name") or fields.get("authority_name")),
            clean(fields.get("vendor_name")),
            clean(fields.get("start_date") or fields.get("fiscal_year_end_date"))[:10])


def exceeds(actual, base, pct):
    return bool(base and actual and base > 0 and actual - base >= 1_000_000
                and (actual - base) * 100 >= base * pct)


def analyze(rows, synthetic=False):
    leads, bids, notices = [], defaultdict(list), defaultdict(list)
    stats = defaultdict(lambda: defaultdict(int))

    def add(code, items, observation):
        items = sorted(items, key=lambda r: r["fields"]["row_id"])
        source = items[0]["source"]
        buyer, vendor, _ = identity(items[0]["fields"])
        dates = sorted(identity(item["fields"])[2] for item in items)
        period = dates[0] if dates[0] == dates[-1] else f"{dates[0]} – {dates[-1]}"
        # Review identity excludes page order, fetch time and unrelated rows.
        key_data = [RULE_VERSION, synthetic, source, code, [r["fields"] for r in items]]
        leads.append(dict(id=digest(encode(key_data))[:16], code=code, buyer=buyer,
                          vendor=vendor, period=period, source=source, observation=observation,
                          rows=items))

    for row in rows:
        s, f = row["source"], row["fields"]
        counts = stats[s]
        counts["rows"] += 1
        buyer, vendor, date = identity(f)
        if not (buyer and vendor and date):
            counts["missing_party_or_date"] += 1
            continue
        party = (key(buyer), key(vendor))
        contract = cents(f.get("contract_amount"))
        if s == "nyc":
            pin = key(f.get("pin"))
            if (pin not in {"", "na", "n/a", "none", "0", "-"} and f.get("request_id")
                    and contract and contract > 0):
                counts["notice_eligible"] += 1
                notices[party + (pin,)].append(row)
            continue

        annual = cents(f.get("amount_expended_for_fiscal_year"))
        cumulative = cents(f.get("amount_expended_to_date"))
        amount = annual if cumulative is None else cumulative
        basis = "Fiscal-year spending" if cumulative is None else "Cumulative spending"
        if amount and amount > 0 and contract and contract > 0:
            counts["total_eligible"] += 1
            if exceeds(amount, contract, 10):
                add("total", [row], f"{basis} of {money(amount)} exceeds the reported "
                    f"contract value of {money(contract)} by {money(amount - contract)}.")

        process = key(f.get("award_process"))
        fmv = cents(f.get("fair_market_value"))
        if (process == "authority contract - non-competitive bid" and annual and annual > 0
                and fmv and fmv > 0 and not clean(f.get("fmv_explanation"))):
            counts["market_eligible"] += 1
            if exceeds(annual, fmv, 25):
                add("market", [row], f"Fiscal-year spending of {money(annual)} exceeds the "
                    f"reported market value of {money(fmv)} by {money(annual - fmv)}. "
                    "No explanation appears in this field.")

        number = key(f.get("transaction_number"))
        if (s == "state" and process == "authority contract - competitive bid"
                and re.fullmatch(r"1(?:\.0+)?", str(f.get("number_of_bids_or_proposals_received")))
                and number not in {"", "0", "na", "n/a", "none", "-"}):
            counts["bids_eligible"] += 1
            bids[party + (date,)].append(row)

    for items in bids.values():
        count = len({key(r["fields"]["transaction_number"]) for r in items})
        if count >= 3:
            add("bids", items, f"{count} transaction numbers across {len(items)} records "
                "each report one bid or proposal. Confirm how many solicitations these represent.")
    for items in notices.values():
        amounts = {cents(r["fields"]["contract_amount"]) for r in items}
        ids = {r["fields"]["request_id"] for r in items}
        if len(amounts) >= 2 and len(ids) >= 2:
            methods = {clean(r["fields"].get("selection_method_description")) for r in items}
            context = " All are labeled renewals." if methods == {"Renewal"} else ""
            if len({key(r["fields"].get("short_title")) for r in items}) > 1:
                context += " The notice titles differ."
            add("notice", items, f"{len(ids)} notice IDs for PIN {items[0]['fields']['pin']} "
                f"show amounts from {money(min(amounts))} to {money(max(amounts))}." + context)
    leads.sort(key=lambda x: (x["period"], x["id"]), reverse=True)
    return leads, {s: dict(d) for s, d in stats.items()}
