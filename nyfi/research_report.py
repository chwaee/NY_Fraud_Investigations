"""Offline views that foreground acquisition scope, citations and review gaps."""
from . import county, evidence
from .oversight import snippets
from .html_report import esc, page, table, words
from .store import atomic, encode


def county_view(root, cid):
    path, data = county.replay(root, cid)
    items, mode = data["items"], data["mode"]
    body = '<nav><a href="manifest.json">Acquisition receipts</a><a href="results.json">Complete results</a></nav>'
    body += f'<p>Capture {cid} · County revision {data["revision"]} · {esc(data["created"])}</p>'
    if mode == "index":
        title = "County audit discovery"
        body += """<p>Published entity classes and report issuers are retained. This is a bounded catalog capture.
        A county filter can include authorities and development corporations. Select report URLs from this
        capture for acquisition.</p>"""
        body += f'<p>More OSC pages available · {esc(data["more_available"])}. Complete archive · False.</p>'
        body += table(["Item", "Publisher", "Entity classes", "Title", "Report URL"],
                      ((number, item["publisher"], item["classes"], item["title"], item["url"]) for number, item in enumerate(items)))
    elif mode == "reports":
        title = "Retained county audit reports"
        for number, item in enumerate(items):
            body += f"""<details id="item{number}"><summary>{number} · {esc(item['title'])}</summary><p>{esc(item['publisher'])}
            <br>Published · {esc(item['published'])}<br>Class · {esc(item['classes'])}
            <br>Original SHA-256 · {esc(item['source_sha'])}</p><p>{esc(item['body'])}</p>
            <a href="{esc(item['url'])}">Publisher source · opens online</a></details>"""
    elif mode == "documents":
        title = "County report page text"
        families = {item["family"] for item in items}
        body += f"""<p>{len(items)} nonblank PDF pages from {len(families)} report families.
        Extraction may omit scanned content. Inspect the PDF before relying on the wording or layout.
        Item numbers are stable within this capture.</p>"""
        for number, item in enumerate(items):
            body += f"""<details id="item{number}"><summary>Item {number} · PDF page {item['page']} · {esc(item['title'])}</summary>
            <p>{esc(item['publisher'])}<br>Original SHA-256 · {esc(item['source_sha'])}
            <br>Text SHA-256 · {esc(item['extracted'])}</p><p>{esc(item['body'])}</p>
            <a href="../../objects/{esc(item['source_sha'])}" download="retained-audit.pdf">Download retained PDF</a>
            <a href="{esc(item['url'])}">Publisher PDF · opens online</a></details>"""
    elif mode == "crossref":
        title = "County and state contract references"
        body += """<p>These are literal references in the selected page text. A short number or name can recur.
        Check entity, transaction, period and source lineage before interpreting a mention.
        Missing matches cover these extracted pages only.</p>"""
        for item in items:
            body += f"""<details><summary>{esc(item['payee'])} · {esc(item['short_number'])} · {len(item['mentions'])} page mentions</summary>
            <p>Full state ID {esc(item['contract'])} · {item['pages_searched']} pages searched
            <br>History status · {esc(item['history_status'])}</p>"""
            body += table(["Term", "PDF page", "Publisher", "Extract"],
                          ((mention["term"], mention["page"], mention["publisher_id"], " / ".join(mention["snippets"])) for mention in item["mentions"]))
            body += "</details>"
    else:
        raise ValueError("Unknown county view")
    atomic(path / "results.json", encode(data), replace=True)
    page(path / "review.html", title, body, section="County audit records", workspace=root)
    print("County", cid, "·", mode, "·", len(items), "items ·", path / "review.html")
    return path


def county_search(root, cid, query):
    if not 4 <= len(query) <= 120:
        raise ValueError("Use a literal search of 4–120 characters")
    path, data = county.replay(root, cid)
    if data["mode"] not in ("index", "reports", "documents"):
        raise ValueError("Choose a county index, report library or extracted pages")
    found = []
    for number, item in enumerate(data["items"]):
        hits = snippets(item.get("body") or item["title"], query)
        if hits:
            found.append(dict(item=number, url=item["url"], page=item.get("page"), title=item["title"],
                              publisher=item["publisher"], source_sha=item.get("source_sha", item.get("index_source")),
                              snippets=hits))
    result = dict(capture=cid, query=query, items=found)
    atomic(path / "search.json", encode(result), replace=True)
    body = table(["Item", "PDF page", "Publisher", "Report", "Extract"],
                 ((item["item"], item["page"], item["publisher"], item["title"], " / ".join(item["snippets"])) for item in found))
    page(path / "search.html", "County audit search", body, section="County audit records", workspace=root)
    print(len(found), "matches ·", path / "search.html")


def _evidence_card(root, item):
    body = ""
    citation = item["citation"]
    body += f"""<details id="e{item['id']}" open><summary>{esc(words(item['stance']))} ·
    {esc(citation['publisher'])} · {esc(words(item['authorship']))}</summary>
    <blockquote>{esc(item['quote'])}</blockquote><p>{esc(item['note'])}</p>
    <p>Evidence ID {item['id']}<br>Original SHA-256 {esc(citation['object'])}
    <br>Source family {esc(citation['family'])}<br>Locator {esc(citation['locator'])}
    <br>Occurrences in selected item {item['occurrences']}</p>"""
    body += table(
        ["Dimension", "Recorded assessment", "Reason"],
        ((words(dimension), words(assessment["status"]), assessment["reason"])
         for dimension, assessment in item["assessments"].items()),
    )
    reference = item["reference"]
    source_kind = {"project": "projects", "capital_payment": "state_checks"}.get(reference["kind"], reference["kind"])
    if source_kind in ("county", "oversight", "projects", "state_checks"):
        view = root / source_kind / reference["capture"] / "review.html"
        target = "manifest.json"
        if view.is_file():
            target = "review.html"
            if f'id="item{reference["item"]}"'.encode() in view.read_bytes():
                target += f'#item{reference["item"]}'
        body += f'<p><a href="../../{source_kind}/{reference["capture"]}/{target}">Retained source record</a></p>'
    suffix = "html"
    if citation["locator"].get("pdf_page"):
        suffix = "pdf"
    elif reference["kind"] == "payment":
        suffix = "zip"
    elif reference["kind"] == "capital_payment":
        suffix = "json"
    body += f'<p><a href="../../objects/{esc(citation["object"])}" download="retained-source.{suffix}">Download retained original</a></p>'
    body += "</details>"
    return body


def claim_view(root, cid):
    path, data = evidence.replay(root, cid)
    body = f"""<nav><a href="manifest.json">Claim record</a><a href="results.json">Evidence and history</a></nav>
    <p>{esc(data['statement'])}</p><p>Entity or program · {esc(data['entity'])}
    <br>Period · {esc(data['period']['start'])} through {esc(data['period']['end'])}</p>
    <section><h2>What has been documented</h2>
    <p>{len(data['items'])} evidence links · {data['distinct_originals']} original objects ·
    {data['source_families']} source families · {data['publishers']} publisher identities.
    These counts describe the retained material. They do not establish independence or a probability of fraud.</p>"""
    body += table(["Evidence position", "Links"], ((words(stance), count) for stance, count in data["stances"].items()))
    body += "<h3>Review gaps</h3>" + table(["Assessment", "Items needing review"],
                                          ((words(dimension), count) for dimension, count in data["review_gaps"].items()))
    body += "</section><section><h2>Acquisition questions</h2><ul>"
    body += "".join("<li>" + esc(question) + "</li>" for question in data["questions"]) + "</ul></section>"
    body += "".join(_evidence_card(root, item) for item in data["items"])
    body += "<section><h2>Append-only review history</h2>"
    body += table(["Recorded", "Event", "Authorship", "Position", "Note"],
                  ((event["recorded"], event["type"], event["authorship"], event["stance"], event["note"])
                   for event in data["events"]))
    body += "</section>"
    atomic(path / "results.json", encode(data), replace=True)
    page(path / "review.html", "Evidence review", body, section="Evidence and acquisition", workspace=root)
    print("Claim", cid, "·", len(data["items"]), "citations ·", path / "review.html")
    return path
