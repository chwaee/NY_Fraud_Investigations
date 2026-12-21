"""Keep follow-up evidence separate from the original screening runs."""
from collections import Counter, defaultdict
import json
import time
from urllib.parse import urlencode, urlsplit
from datetime import datetime

from . import checkbook, sources
from .rules import analyze, cents, key
from .store import atomic, check_id, digest, encode, get, load_capture, put, save_capture


def register(root, run, agency, year):
    path, manifest = load_capture(root, "runs", run)
    if "nyc" not in manifest["sources"] or manifest["options"]["synthetic"]:
        raise ValueError("Select a live run containing NYC notices")
    query = checkbook.request("Contracts", agency=agency, year=year)
    return save_capture(root, "checks", {"registry": checkbook.collect(root, query)},
                        type="register", run=path.name, agency=agency, year=year)


def payments(root, register_id, contracts):
    _, registry = replay(root, register_id)
    if (registry["type"] != "register" or not 1 <= len(contracts) <= 10
            or len(set(contracts)) != len(contracts)
            or not set(contracts) <= registry["contracts"].keys()):
        raise ValueError("Choose 1–10 distinct eligible CT1 IDs from a single registry capture")
    pages = {}
    for cid in contracts:
        if pages:
            time.sleep(2)
        pages[cid] = checkbook.collect(root, checkbook.request("Spending", contract=cid))
    return save_capture(root, "checks", pages, type="payments",
                        run=registry["run"], register=register_id)


def history_query(selected):
    names = sorted({r["authority_name"] for r in selected})
    years = [int(r["fiscal_year_end_date"][:4]) for r in selected]
    terms = ",".join("'" + name.replace("'", "''") + "'" for name in names)
    fields = (":id as row_id,authority_name,fiscal_year_end_date,vendor_name,procurement_description,"
              "transaction_number,contract_amount,amount_expended_for_fiscal_year,amount_expended_to_date,"
              "award_date,end_date,award_process")
    params = {"$select": fields,
              "$where": f"authority_name IN ({terms}) AND fiscal_year_end_date >= '{min(years)-4}-01-01' "
                        f"AND fiscal_year_end_date < '{max(years)+1}-01-01'",
              "$order": "authority_name,fiscal_year_end_date,:id", "$limit": 10001}
    return f"https://{sources.NYS}/resource/{sources.SOURCES['state'][1]}.json?" + urlencode(params)


def targets(rows, ids):
    leads, _ = analyze(rows)
    chosen = {l["id"]: l["rows"][0]["fields"] for l in leads
              if l["code"] == "total" and l["source"] == "state" and l["id"] in ids}
    if len(ids) != len(chosen) or not 1 <= len(ids) <= 10:
        raise ValueError("Choose 1–10 distinct state spending leads from this run")
    return chosen


def history(root, run, ids):
    path, manifest = load_capture(root, "runs", run)
    if manifest["options"]["synthetic"]:
        raise ValueError("Use a live run")
    selected = targets(sources.read_rows(root, manifest), ids)
    records, page = sources.fetch(root, history_query(selected.values()))
    if not isinstance(records, list) or len(records) >= 10001:
        raise ValueError("History capped. Narrow the selection to fewer authorities.")
    return save_capture(root, "checks", {"history": page}, type="history", run=path.name, leads=ids)


def reference(root, run, lead, document, receipt, note):
    """Attach a public record and a source-specific observation without setting a disposition."""
    path, manifest = load_capture(root, "runs", run)
    leads, _ = analyze(sources.read_rows(root, manifest), manifest["options"]["synthetic"])
    if not any(l["id"] == lead for l in leads):
        raise ValueError("No such lead in this run")
    if not document.is_file() or document.stat().st_size > 50_000_000:
        raise ValueError("Provide a regular file up to 50 MB")
    meta = json.loads(receipt.read_bytes())
    url = urlsplit(meta["url"])
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or not datetime.fromisoformat(meta["retrieved"]).tzinfo):
        raise ValueError("Include a public HTTPS source and timezone-aware retrieval timestamp")
    summary = note.read_text(encoding="utf-8").strip()
    if not 1 <= len(summary) <= 1500:
        raise ValueError("Supply a brief observation with page references for the private board")
    body = document.read_bytes()
    if not body or digest(body) != meta["sha256"] or len(body) != meta["size"]:
        raise ValueError("Document differs from supplied receipt")
    put(root, body)
    return save_capture(root, "checks", {"document": meta}, type="reference",
                        run=path.name, lead=lead, observation=summary)


def roll_forward(current, records):
    """Context only. Historical filings may have no transaction ID or a reused award date."""
    keys = ("authority_name", "vendor_name", "procurement_description", "award_date")
    if not all(key(current.get(k)) for k in keys):
        return dict(status="incomplete_key")
    fiscal = current["fiscal_year_end_date"][:10]
    prev_year = int(fiscal[:4]) - 1
    candidates = []
    for index, row in enumerate(records):
        if row["fiscal_year_end_date"][:10] != str(prev_year) + fiscal[4:]:
            continue
        if not all(key(row.get(k)) == key(current[k]) for k in keys):
            continue
        if (row.get("transaction_number") and current.get("transaction_number")
                and key(row["transaction_number"]) != key(current["transaction_number"])):
            continue
        candidates.append((index, row))
    if len(candidates) != 1:
        return dict(status="ambiguous" if candidates else "unmatched", count=len(candidates))
    offset, prior = candidates[0]
    result = dict(prior_offset=offset, prior_row_id=prior["row_id"],
                  prior_has_id=bool(prior.get("transaction_number")),
                  prior_total_cents=cents(prior.get("amount_expended_to_date")),
                  total_cents=cents(current.get("amount_expended_to_date")),
                  annual_cents=cents(current.get("amount_expended_for_fiscal_year")))
    before, after, annual = (result[k] for k in ("prior_total_cents", "total_cents", "annual_cents"))
    if None in (before, after, annual):
        return dict(result, status="missing_amount")
    delta = after - before
    return dict(result, status="consistent" if delta == annual else "difference",
                change_cents=delta, difference_cents=delta - annual,
                annual_equals_value=annual == cents(current.get("contract_amount")),
                repeated_annual=annual == cents(prior.get("amount_expended_for_fiscal_year")))


def notice_links(rows, registry, agency):
    links = {}
    reverse = defaultdict(list)
    for row in rows:
        f = row["fields"]
        if row["source"] != "nyc" or not f.get("pin", "").startswith(agency):
            continue
        link = checkbook.compare_notice(f, registry)
        links[f["row_id"]] = dict(link, request=f.get("request_id"), offset=row["offset"], page=row["page"])
        if link["status"] == "aligned":
            reverse[link["candidates"][0]["contract"]].append(f["row_id"])
    for group in reverse.values():
        if len(group) > 1:
            for rid in group:
                links[rid]["status"] = "shared_registration"
    return links


def api_rows(root, page, query):
    body = get(root, page["sha256"])
    if (page["size"] != len(body) or page["url"] != checkbook.API
            or page["request"] != query or page["status"] != 200):
        raise ValueError("Checkbook receipt mismatch")
    return checkbook.parse(body, query)


def replay(root, capture):
    path, manifest = load_capture(root, "checks", check_id(capture))
    opts, pages = manifest["options"], manifest["sources"]
    kind = opts["type"]
    result = dict(opts, capture=capture, created=manifest["created"], sources=pages)
    if kind == "payments":
        _, register_manifest = load_capture(root, "checks", opts["register"])
        if (register_manifest["options"]["type"] != "register"
                or register_manifest["options"]["run"] != opts["run"]):
            raise ValueError("Wrong registry reference")
        _, registry = replay(root, opts["register"])
        results = {}
        for cid, page in pages.items():
            contract = registry["contracts"][cid]
            lines = api_rows(root, page, checkbook.request("Spending", contract=cid))
            results[cid] = dict(checkbook.reconcile(contract, lines), contract=contract)
        return path, dict(result, results=results)

    _, run = load_capture(root, "runs", opts["run"])
    if kind == "reference":
        source = pages["document"]
        if len(get(root, source["sha256"])) != source["size"]:
            raise ValueError("Reference length mismatch")
        return path, result
    rows = sources.read_rows(root, run)
    if kind == "register":
        query = checkbook.request("Contracts", agency=opts["agency"], year=opts["year"])
        raw = api_rows(root, pages["registry"], query)
        registry, excluded = checkbook.contracts(raw, opts["agency"])
        links = notice_links(rows, registry, opts["agency"])
        return path, dict(result, contracts=registry, excluded=excluded, links=links,
                          counts=dict(Counter(l["status"] for l in links.values())))
    if kind == "history":
        selected = targets(rows, opts["leads"])
        page = pages["history"]
        body = get(root, page["sha256"])
        records = json.loads(body)
        if (page["url"] != history_query(selected.values()) or len(body) != page["size"]
                or len(records) > 10000 or len({r["row_id"] for r in records}) != len(records)):
            raise ValueError("Invalid history receipt, duplicate IDs or truncated response")
        results = {lid: roll_forward(current, records) for lid, current in selected.items()}
        return path, dict(result, results=results)
    raise ValueError("Unknown check type")


def render(root, capture):
    path, data = replay(root, capture)
    atomic(path / "results.json", encode(data), replace=True)
    print(data["type"], capture, "• run", data["run"])
    if data["type"] == "register":
        print("Eligible contracts", len(data["contracts"]), "• notice comparisons", data["counts"])
    elif "results" in data:
        for identifier, item in data["results"].items():
            print(identifier, item["status"], "• difference in cents", item.get("difference_cents"))
    print("Private results", path / "results.json")


def dollars(value):
    if value is None:
        return "unknown"
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value) // 100:,}.{abs(value) % 100:02d}"


def context(root, run_id, leads):
    """Build case-scoped annotations only from verified inputs. Never change a lead ID or review."""
    notes = defaultdict(list)
    wanted = {r["fields"]["row_id"]: l["id"] for l in leads if l["code"] == "notice"
              for r in l["rows"]}
    registries = {}
    payments_by_id = defaultdict(list)
    for file in sorted((root / "checks").glob("*/manifest.json")):
        cid = file.parent.name
        _, m = load_capture(root, "checks", cid)
        if m["options"]["run"] != run_id:
            continue
        _, check = replay(root, cid)
        if check["type"] == "reference":
            notes[check["lead"]].append(dict(title="Document observation", capture=cid,
                                             text=check["observation"], url=check["sources"]["document"]["url"]))
        elif check["type"] == "history":
            for lid, r in check["results"].items():
                text = "No unique comparison with complete amounts."
                if "difference_cents" in r:
                    text = (f"Reported annual spending {dollars(r['annual_cents'])}. "
                            f"Change in cumulative spending {dollars(r['change_cents'])}. "
                            f"Difference {dollars(r['difference_cents'])}.")
                    if r["annual_equals_value"]:
                        text += " Annual spending equals the stated value. Verify the period covered."
                    if r["repeated_annual"]:
                        text += " The prior filing shows the same annual amount."
                    if not r["prior_has_id"]:
                        text += " The earlier row has no transaction number."
                notes[lid].append(dict(title="Prior filing · " + r["status"], text=text, capture=cid))
        elif check["type"] == "register":
            registries[cid] = check
        elif check["type"] == "payments":
            for contract, result in check["results"].items():
                payments_by_id[check["register"], contract].append((cid, result))

    for rid, registry in registries.items():
        for row_id in wanted.keys() & registry["links"].keys():
            link = registry["links"][row_id]
            lid = wanted[row_id]
            title = f"Notice {link['request']} · {link['status'].replace('_', ' ')}"
            if not link["candidates"]:
                notes[lid].append(dict(title=title, capture=rid,
                                      text="No candidate in this agency and fiscal year selection."))
            for candidate in link["candidates"]:
                contract = candidate["contract"]
                row = registry["contracts"][contract]
                text = (f"{contract} · {row['prime_contract_start_date']} to {row['prime_contract_end_date']}. "
                        f"Original amount {dollars(cents(row['prime_contract_original_amount']))}. "
                        f"Registered {candidate['lag_days']} days before publication.")
                if candidate["amount_basis"] == "whole_dollar":
                    text += " Amount agrees after rounding to whole dollars."
                if link["status"] != "aligned":
                    text += " Candidate only. Do not attribute payments to this notice."
                notes[lid].append(dict(title=title, text=text, capture=rid))
                for pid, p in payments_by_id[rid, contract]:
                    text = (f"{len(p['accepted'])} accepted lines on {p['documents']} documents "
                            f"total {dollars(p['accepted_cents'])}. "
                            f"Reported to date {dollars(p['reported_cents'])}. "
                            f"Held lines {len(p['held'])}.")
                    late = sum(r["outside_term"] for r in p["accepted"])
                    if late:
                        text += f" Outside-term lines ({late}) require a service-date check."
                    notes[lid].append(dict(title=f"Contract {contract} · {p['status'].replace('_', ' ')}",
                                           capture=pid, text=text))
    return dict(notes)
