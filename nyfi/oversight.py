"""Separate, revisioned oversight context for payment investigations."""
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.parse import urljoin

from . import oversight_sources as source, state_checks, state_ledger
from .rules import clean, key
from .store import encode, get, load_capture, put, save_capture

REVISION = 1


def label(value):
    # Punctuation-only candidates retain every word, including legal suffixes and accents.
    return " ".join(re.findall(r"[^\W_]+", key(value)))


def relation(day, start, end):
    if day < start:
        return "before"
    if day == start or day == end:
        return "boundary"
    if end is None:
        return "after_determination"
    return "within_dates" if day < end else "after_end"


def validate(root, capture):
    path, m = load_capture(root, "oversight", capture)
    if m["options"]["revision"] != REVISION:
        raise ValueError("Unknown oversight revision")
    return path, m


def registry_match(root, registry_id, lid):
    _, m = validate(root, registry_id)
    if m["options"]["mode"] != "registry":
        raise ValueError("A registry snapshot is required")
    source.registry_rows(root, m)
    path, _, conn = state_ledger.connect(root, lid)
    conn.close()
    return save_capture(root, "oversight", {}, mode="registry_match", revision=REVISION,
                        registry=registry_id, ledger=path.name)


def compare_registry(conn, records):
    payees = defaultdict(list)
    for payee in conn.execute("SELECT DISTINCT payee FROM payments WHERE payee<>''"):
        normalized = label(payee[0])
        if normalized:
            payees[normalized].append(payee[0])
    items = []
    for record in records:
        for field in ("name", "alias"):
            name = record[field]
            if not label(name):
                continue
            for payee in payees[label(name)]:
                rows = [dict(r) for r in conn.execute(
                    "SELECT * FROM payments WHERE payee=? ORDER BY contract,paid,line", (payee,))]
                by_contract = defaultdict(list)
                for p in rows:
                    by_contract[p["contract"], p["vendor_id"]].append(p)
                for (cid, vendor), payments in by_contract.items():
                    chronology = Counter(relation(p["paid"], record["start"], record["end"]) for p in payments)
                    items.append(dict(record=record, field=field, payee=payee,
                                      basis="exact_label" if key(payee) == key(name) else "punctuation",
                                      contract=cid, vendor_id=vendor, kinds=dict(Counter(p["kind"] for p in payments)),
                                      units=sorted({p["agency"] for p in payments}), lines=len(payments),
                                      chronology=dict(chronology), first=payments[0]["paid"], last=payments[-1]["paid"],
                                      examples=[dict(line=p["line"], paid=p["paid"], cents=p["cents"],
                                                     document=p["voucher"], purpose=p["purpose"],
                                                     relation=relation(p["paid"], record["start"], record["end"]))
                                                for p in payments[:50]]))
    return dict(items=items, registry_rows=len(records),
                matched_records=len({(i["record"]["source"], i["record"]["row"]) for i in items}),
                vendor_ids=len({i["vendor_id"] for i in items}),
                contract_references=len({i["contract"] for i in items}))


def parse_audit(root, receipt):
    if not source.audit_url(receipt["url"]):
        raise ValueError("Use an OSC audit report page")
    p = source.page(root, receipt)
    title = clean(p.meta.get("og:title"))
    body = "".join(p.scopes).strip()
    issued = clean("".join(p.fields.get("field--name-field-issued-date", []))).removeprefix("Issued Date").strip()
    agency = clean("".join(p.fields.get("field--name-field-ctsga-agency-authority", [])))
    agency = agency.removeprefix("Agency/Authority").strip()
    if (not title or len(body) < 100 or not agency or not issued
            or p.meta.get("og:url") != receipt["url"]):
        raise ValueError("Unrecognized OSC audit page or metadata")
    reports = sorted(set(re.findall(r"\b20\d{2}-[A-Z]-[0-9]{1,4}\b",
                                   " ".join(t for _, t in p.links) + " " + body)))
    related = sorted({urljoin(receipt["url"], href) for href, _ in p.links
                      if source.audit_url(urljoin(receipt["url"], href))
                      and urljoin(receipt["url"], href) != receipt["url"]})
    pdfs = sorted({urljoin(receipt["url"], href) for href, _ in p.links
                   if source.audit_pdf(urljoin(receipt["url"], href))})
    return dict(title=title, issued=source.us_date(issued), agency=agency, body=body,
                reports=reports, related=related, pdfs=pdfs, source=receipt["sha256"], url=receipt["url"])


def audit_capture(root, urls):
    if not 1 <= len(urls) <= 12 or len(urls) != len(set(urls)) or not all(source.audit_url(u) for u in urls):
        raise ValueError("Choose 1–12 distinct OSC audit report page URLs")
    receipts = {}
    for n, url in enumerate(urls):
        if n:
            time.sleep(1)
        receipt = source.fetch(root, url)
        parse_audit(root, receipt)
        receipts[str(n)] = receipt
    return save_capture(root, "oversight", receipts, mode="audits", revision=REVISION)


def audit_index(root):
    receipts = {str(n): source.fetch(root, url) for n, url in enumerate(source.AUDIT_INDEXES)}
    return save_capture(root, "oversight", receipts, mode="audit_index", revision=REVISION)


def audit_documents(root, library):
    _, data = replay(root, library)
    if data["mode"] != "audits":
        raise ValueError("An audit library is required")
    urls = sorted({url for item in data["items"] for url in item["pdfs"]})
    if not 1 <= len(urls) <= 24:
        raise ValueError("Choose a library with 1–24 official PDF links")
    version = subprocess.run(["pdftotext", "-v"], capture_output=True, check=True, timeout=10).stderr.decode()
    receipts = {}
    for n, url in enumerate(urls):
        if n:
            time.sleep(1)
        receipt = source.fetch(root, url)
        with tempfile.TemporaryDirectory(dir=root) as folder:
            original, text = Path(folder) / "document.pdf", Path(folder) / "document.txt"
            original.write_bytes(get(root, receipt["sha256"]))
            subprocess.run(["pdftotext", "-layout", str(original), str(text)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=60)
            if not 0 < text.stat().st_size <= 12_000_000:
                raise ValueError("Audit extraction is empty or exceeds bounds")
            output = text.read_bytes()
        receipts[str(n)] = dict(receipt, extracted=put(root, output), extractor=version.strip(),
                                extraction_args=["-layout"], extracted_size=len(output))
    return save_capture(root, "oversight", receipts, mode="audit_documents", revision=REVISION, library=library)


def document_pages(root, m):
    _, library = replay(root, m["options"]["library"])
    urls = {url for item in library["items"] for url in item["pdfs"]}
    if urls != {r["url"] for r in m["sources"].values()}:
        raise ValueError("Audit attachments disagree with library links")
    pages = []
    for receipt in m["sources"].values():
        raw = get(root, receipt["sha256"])
        text = get(root, receipt["extracted"])
        if (not source.audit_pdf(receipt["url"]) or not raw.startswith(b"%PDF-")
                or len(raw) != receipt["size"] or len(text) != receipt["extracted_size"]):
            raise ValueError("Audit attachment or extraction changed")
        for n, part in enumerate(text.decode("utf-8").split("\f"), 1):
            if clean(part):
                pages.append(dict(url=receipt["url"], source=receipt["sha256"], extracted=receipt["extracted"],
                                  page=n, body=part))
    return pages


def audit_links(root, m):
    found = {}
    for receipt in m["sources"].values():
        if receipt["url"] not in source.AUDIT_INDEXES:
            raise ValueError("Unrecognized audit index")
        p = source.page(root, receipt)
        for href, title in p.links:
            url = urljoin(receipt["url"], href)
            if source.audit_url(url) and title:
                found[url] = dict(title=title, url=url, source=receipt["sha256"])
    if not found:
        raise ValueError("No report links in this audit index")
    return sorted(found.values(), key=lambda i: i["url"], reverse=True)


def wcb_capture(root, check):
    _, m = load_capture(root, "state_checks", check)
    _, r = state_checks.replay(root, check)
    if r["mode"] != "ogs":
        raise ValueError("WCB search needs an OGS comparison")
    # Search full public names, without removing words or inventing aliases.
    names = sorted({clean(i["source"]["vendor"]) for i in r["items"] if i["status"] == "amount_unresolved"})
    if not 1 <= len(names) <= 12 or any(not 1 <= len(n) <= 120 for n in names):
        raise ValueError("Choose an OGS comparison with 1–12 bounded unresolved vendor labels")
    receipts = {}
    for n, name in enumerate(names):
        if n:
            time.sleep(1)
        receipt = source.fetch(root, source.DOL, source.dol_form("wcbSearch", name))
        p = source.page(root, receipt)
        _, total, first, last, _ = source.parse_dol(p, receipt["sha256"], "WCB")
        if last < total:
            raise ValueError("Targeted WCB results exceed one page")
        receipts[str(n)] = receipt
    return save_capture(root, "oversight", receipts, mode="wcb", revision=REVISION, check=check)


def snippets(text, term):
    if len(clean(term)) < 4:
        return []
    # Whitespace-normalized, case-insensitive literal text with word boundaries.
    text = clean(text)
    pattern = re.compile(r"(?<!\w)" + re.escape(clean(term)) + r"(?!\w)", re.I)
    return [text[max(0, m.start()-100):m.end()+150] for m in list(pattern.finditer(text))[:3]]


def context_capture(root, library, registry_id, check, histories, documents=None):
    for cid, mode in [(library, "audits"), (registry_id, "registry")]:
        _, m = validate(root, cid)
        if m["options"]["mode"] != mode:
            raise ValueError("Wrong oversight capture mode")
    _, r = state_checks.replay(root, check)
    if r["mode"] != "ogs":
        raise ValueError("Context needs an OGS comparison")
    if len(histories) > 12 or len(histories) != len(set(histories)):
        raise ValueError("Use up to 12 distinct saved contract comparisons")
    for cid in histories:
        if state_checks.replay(root, cid)[1]["ledger"] != r["ledger"]:
            raise ValueError("History and payment ledger disagree")
    if documents:
        _, dm = validate(root, documents)
        if dm["options"].get("mode") != "audit_documents" or dm["options"].get("library") != library:
            raise ValueError("Documents and audit library disagree")
    return save_capture(root, "oversight", {}, mode="context", revision=REVISION,
                        library=library, registry=registry_id, check=check, histories=histories, documents=documents)


def context(root, options, *, allow_build=True):
    _, r = state_checks.replay(root, options["check"], allow_build=allow_build)
    _, library = validate(root, options["library"])
    _, registry = validate(root, options["registry"])
    audits = [parse_audit(root, page) for page in library["sources"].values()]
    documents = []
    if options.get("documents"):
        _, docs = validate(root, options["documents"])
        if docs["options"].get("library") != options["library"]:
            raise ValueError("Audit document library changed")
        documents = document_pages(root, docs)
    records = source.registry_rows(root, registry)
    histories = defaultdict(list)
    for cid in options["histories"]:
        _, h = state_checks.replay(root, cid, allow_build=allow_build)
        if h["ledger"] != r["ledger"]:
            raise ValueError("History and payment ledger disagree")
        for item in h["items"]:
            histories[item["contract"]["contract"]].append(dict(capture=cid, **item))
    items = []
    targets = [i for i in r["items"] if i["status"] == "amount_unresolved"]
    for target in targets:
        cid = clean(target["source"]["contractnumber"])
        candidates = histories[cid]
        names = {clean(target["source"]["vendor"])}
        names.update(i["contract"]["payee"] for i in candidates)
        names.update(i["detail"].get("fields", {}).get("Vendor Name", "") for i in candidates)
        names.discard("")
        short = {i["detail"].get("fields", {}).get("Contract Number", "") for i in candidates}
        linked_audits = []
        for audit in audits:
            matched = {name: snippets(audit["body"], name) for name in names}
            matched = {name: hits for name, hits in matched.items() if hits}
            ids = {v: snippets(audit["body"], v) for v in short if v}
            ids = {v: hits for v, hits in ids.items() if hits}
            linked_audits.append(dict(url=audit["url"], title=audit["title"], source=audit["source"],
                                     issued=audit["issued"], name_mentions=matched, short_number_mentions=ids,
                                     status="literal_mention" if matched or ids else "context_only"))
        mentions = []
        for doc in documents:
            for term in sorted(names | {s for s in short if s}):
                found = snippets(doc["body"], term)
                if found:
                    mentions.append(dict(url=doc["url"], source=doc["source"], extracted=doc["extracted"],
                                         page=doc["page"], term=term, snippets=found))
        hits = [record for record in records if any(label(n) and label(n) in
                (label(record["name"]), label(record["alias"])) for n in names)]
        items.append(dict(source=target["source"], difference_cents=target.get("difference_cents"),
                          remaining_lines=target["remaining_lines"], contract=cid, names=sorted(names),
                          registry_candidates=hits, audits=linked_audits,
                          document_mentions=mentions,
                          histories=[dict(capture=i["capture"], status=i["status"], issues=i["issues"],
                                          timing=i["timing"]) for i in candidates]))
    return dict(items=items, audits=[{k: v for k, v in a.items() if k != "body"} for a in audits],
                scope="Selected OSC summary pages and current DOL/OGS snapshot. No historic clearance.")


def replay(root, capture, *, allow_build=True):
    path, m = validate(root, capture)
    options, mode = m["options"], m["options"]["mode"]
    if mode == "registry":
        result = dict(items=source.registry_rows(root, m))
    elif mode == "registry_match":
        _, reg = validate(root, options["registry"])
        _, ledger, conn = state_ledger.connect(root, options["ledger"], allow_build=allow_build)
        with closing(conn):
            result = compare_registry(conn, source.registry_rows(root, reg))
        result["year"] = ledger["options"]["year"]
    elif mode == "audits":
        result = dict(items=[parse_audit(root, r) for r in m["sources"].values()])
    elif mode == "audit_index":
        result = dict(items=audit_links(root, m))
    elif mode == "audit_documents":
        result = dict(items=document_pages(root, m))
    elif mode == "wcb":
        results = []
        for r in m["sources"].values():
            form = r.get("form", {})
            if r["url"] != source.DOL or form != source.dol_form("wcbSearch", form.get("employerName", "")):
                raise ValueError("Wrong WCB search receipt")
            rows, total, _, last, _ = source.parse_dol(source.page(root, r), r["sha256"], "WCB")
            if last != total:
                raise ValueError("Incomplete WCB search")
            results.append(dict(query=form["employerName"], source=r["sha256"], records=rows))
        result = dict(items=results)
    elif mode == "context":
        result = context(root, options, allow_build=allow_build)
    elif mode == "award_context":
        result = award_context(root, options, allow_build=allow_build)
    else:
        raise ValueError("Unrecognized oversight mode")
    return path, dict(options | result, capture=path.name, created=m["created"])


def verify(root, capture):
    path, data = replay(root, capture, allow_build=False)
    saved = path / "results.json"
    if saved.exists() and saved.read_bytes() != encode(data):
        raise ValueError("Oversight result differs from replay")
    return data


def award_capture(root, match, histories):
    _, r = replay(root, match)
    if r["mode"] != "registry_match" or not 1 <= len(histories) <= 12 or len(histories) != len(set(histories)):
        raise ValueError("Use a registry comparison and 1–12 saved contract comparisons")
    for cid in histories:
        _, data = state_checks.replay(root, cid)
        if data["ledger"] != r["ledger"] or data["mode"] == "ogs":
            raise ValueError("Histories must use the comparison ledger")
    return save_capture(root, "oversight", {}, mode="award_context", revision=REVISION,
                        match=match, histories=histories)


def award_context(root, options, *, allow_build=True):
    _, compared = replay(root, options["match"], allow_build=allow_build)
    by_contract = defaultdict(list)
    for cid in options["histories"]:
        _, h = state_checks.replay(root, cid, allow_build=allow_build)
        if h["ledger"] != compared["ledger"]:
            raise ValueError("Award history ledger changed")
        for i in h["items"]:
            by_contract[i["contract"]["contract"]].append(dict(capture=cid, **i))
    items = []
    for candidate in compared["items"]:
        row = dict(candidate)
        h = by_contract[candidate["contract"]]
        if len(h) != 1 or h[0]["status"] != "aligned":
            row.update(status="history_review", history=[i["capture"] for i in h])
        else:
            history = h[0]
            original = history["detail"]["events"][0]
            row.update(status="date_context", history=[history["capture"]],
                       original_approved=original["approved"], original_start=original["start"],
                       approval_relation=relation(original["approved"], candidate["record"]["start"],
                                                  candidate["record"]["end"]),
                       start_relation=relation(original["start"], candidate["record"]["start"],
                                               candidate["record"]["end"]),
                       contract_number=history["detail"]["fields"]["Contract Number"])
        items.append(row)
    return dict(items=items, ledger=compared["ledger"], match=options["match"])
