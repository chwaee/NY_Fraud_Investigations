"""Private offline views for public oversight context and local cross-references."""
from collections import Counter

from . import oversight
from .html_report import esc, page, table, words
from .state_report import cash
from .store import atomic, digest, encode


def candidate_anchor(item):
    return "r" + digest(encode([item["record"]["source"], item["record"]["row"], item["field"],
                               item["contract"], item["vendor_id"], item["payee"]]))[:16]


def receipt(record):
    return str(record["source"]) + " · row " + str(record["row"])


def source_rows(items):
    return table(["Record", "Kind", "Name", "Agency", "From", "Through"],
                 ((receipt(i), words(i["kind"]), i["name"], i["agency"], i["start"], i["end"]) for i in items))


def activity(item):
    record = item["record"]
    body = f"""<p>Source {esc(receipt(record))}<br>{esc(record['name'])} · {esc(words(record['kind']))}
    <br>Period {esc(record['start'])} through {esc(record['end'] or 'not supplied')}
    <br>Label comparison · {esc(words(item['basis']))} · {esc(item['field'])}
    <br>OSC vendor ID {esc(item['vendor_id'])} · {esc(', '.join(item['units']))}</p>"""
    body += table(["Date relation", "Payment lines"], ((words(k), v) for k, v in sorted(item["chronology"].items())))
    if item.get("status") == "date_context":
        body += table(["Original approval", "Relation", "Original effective start", "Relation"],
                      [(item["original_approved"], words(item["approval_relation"]),
                        item["original_start"], words(item["start_relation"]))])
    for history in item.get("history", []):
        body += f'<p><a href="../../state_checks/{history}/review.html#c{esc(item["contract"])}">Contract history {history}</a></p>'
    body += table(["ZIP line", "Paid", "Document", "Amount", "Purpose", "Date relation"],
                  ((p["line"], p["paid"], p["document"], cash(p["cents"]), p["purpose"], words(p["relation"]))
                   for p in item["examples"]))
    if item["lines"] > len(item["examples"]):
        body += "<p>First 50 lines displayed. Use state-find for the remaining contract-bearing lines.</p>"
    return body


def render(root, capture):
    path, data = oversight.replay(root, capture)
    mode, items = data["mode"], data["items"]
    body = f"""<nav><a href="manifest.json">Source receipts</a><a href="results.json">Complete results</a></nav>
    <p>Capture {esc(path.name)} · Oversight revision {data['revision']} · {esc(data['created'])}</p>"""
    if mode == "registry":
        title = "Responsibility and debarment snapshot"
        body += "<p>OGS non-responsibility determinations and the unfiltered DOL list. WCB searches are separate. " \
                "Dates and source rows are retained. A current list cannot establish historical clearance.</p>"
        body += source_rows(items)
    elif mode in ("registry_match", "award_context"):
        title = "Vendor responsibility context"
        body += """<p>All items are name candidates requiring entity verification. No tax-ID comparison was made.
        Non-responsibility, public work debarment, contract approval and payment dates have different scopes.
        Check the determination, original award, waivers, amendments and service period.
        Date relations concern only the displayed dates.</p>"""
        body += table(["List and match basis", "Candidate references"],
                      ((" · ".join(map(words, k)), n) for k, n in sorted(Counter(
                          (i["record"]["kind"], i["basis"]) for i in items).items())))
        for i in items:
            title_line = f"{i['payee']} · {i['contract']} · {i['lines']} payment lines"
            body += f'<details id="{candidate_anchor(i)}"><summary>{esc(title_line)}</summary>{activity(i)}</details>'
    elif mode == "audits":
        title = "Selected OSC audit library"
        body += "<p>This library contains selected report summary pages. Add the linked PDF attachments with " \
                "audit-documents for full-text checks, including agency responses and follow-ups.</p>"
        for n, item in enumerate(items):
            body += f"""<details id="item{n}"><summary>{esc(item['title'])} · {esc(item['issued'])}</summary>
            <p>{esc(item['agency'])} · {esc(', '.join(item['reports']))}
            <br>Source SHA-256 {esc(item['source'])}</p><p>{esc(item['body'])}</p>
            <a href="{esc(item['url'])}">Official report page · opens online</a></details>"""
    elif mode == "audit_documents":
        title = "Audit attachments and page text"
        body += "<p>Page numbers count PDF pages. Extraction preserves a text copy with its own hash. " \
                "Check the original PDF for layout, scans and transcription gaps.</p>"
        for n, i in enumerate(items):
            body += f"""<details id="item{n}"><summary>{esc(i['url'].rsplit('/',1)[-1])} · PDF page {i['page']}</summary>
            <p>Original SHA-256 {esc(i['source'])} · Text SHA-256 {esc(i['extracted'])}</p>
            <p>{esc(i['body'])}</p><a href="../../objects/{esc(i['source'])}" download="retained-audit.pdf">Download retained PDF</a></details>"""
    elif mode == "audit_index":
        title = "Public audit discovery"
        body += "<p>Links from the two captured OSC indexes. Their coverage is partial. " \
                "Select official report page URLs in a private file and use audit-capture to retain them.</p>"
        body += table(["Title", "Report URL", "Index SHA-256"], ((i["title"], i["url"], i["source"]) for i in items))
    elif mode == "wcb":
        title = "Targeted WCB search receipts"
        body += "<p>Queries use the complete public OGS vendor labels. Empty search results apply only to those " \
                "queries and the retrieval date. Check aliases and legal identity before interpreting them.</p>"
        body += table(["Employer query", "Records returned", "Response SHA-256"],
                      ((i["query"], len(i["records"]), i["source"]) for i in items))
        for i in items:
            if i["records"]:
                body += source_rows(i["records"])
    elif mode == "context":
        title = "Unresolved amounts with oversight context"
        body += "<p>Literal text matches need identity and scope " \
                "checks. Missing matches cover the selected sources only. Agency-wide audit findings can guide " \
                "questions about controls, without explaining an individual payment.</p>"
        for item in items:
            s = item["source"]
            cid = item["contract"]
            body += f"""<details id="c{cid}"><summary>{esc(s['vendor'])} · {cash(oversight.state_checks.cents(s['paymentamount']))}
            · OGS row {esc(s['row_id'])}</summary><p>Contract ID {cid}
            <br>Unused quarter lines · {esc(', '.join(map(str, item['remaining_lines'])) or 'None')}
            <br>OSC minus OGS for sole unused line · {cash(item['difference_cents'])}</p>"""
            body += "<p>Registry name candidates · " + str(len(item["registry_candidates"])) + "</p>"
            if item["registry_candidates"]:
                body += source_rows(item["registry_candidates"])
            for history in item["histories"]:
                body += f'<p><a href="../../state_checks/{history["capture"]}/review.html#c{cid}">Contract history</a></p>'
            body += table(["Audit", "Published", "Literal summary references"],
                          ((a["title"], a["issued"], words(a["status"])) for a in item["audits"]))
            body += table(["PDF", "Page", "Term", "Extract"],
                          ((i["url"].rsplit("/",1)[-1], i["page"], i["term"], " / ".join(i["snippets"]))
                           for i in item["document_mentions"]))
            body += f"<p>{len(item['document_mentions'])} PDF page mentions in the retained extraction.</p></details>"
    else:
        raise ValueError("Unsupported report mode")
    atomic(path / "results.json", encode(data), replace=True)
    page(path / "review.html", title, body, section="Oversight records", workspace=root)
    print("Oversight", path.name, "·", mode, "·", len(items), "items ·", path / "review.html")
    return path


def search(root, capture, query):
    if not 4 <= len(query) <= 120:
        raise ValueError("Search with a literal string of 4–120 characters")
    path, data = oversight.replay(root, capture)
    mode = data["mode"]
    if mode not in ("audits", "audit_index", "audit_documents"):
        raise ValueError("Use an audit index, library or document capture")
    results = []
    for item in data["items"]:
        text = item.get("body", item["title"] if "title" in item else "")
        found = oversight.snippets(text, query)
        if found:
            results.append(dict(item, snippets=found))
    atomic(path / "search.json", encode(dict(capture=capture, query=query, items=results)), replace=True)
    body = "<p>Literal search results from this capture.</p>" + table(
        ["Document", "Page", "Matches"], ((r.get("title", r["url"]), r.get("page"),
                                         " / ".join(r["snippets"])) for r in results))
    page(path / "search.html", "Audit text search", body, section="Oversight records", workspace=root)
    print(len(results), "results ·", path / "search.html")
