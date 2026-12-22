"""Offline views that foreground acquisition scope, citations and review gaps."""
from . import county, evidence
from .oversight import snippets
from .state_report import esc, page, table, words
from .store import atomic, encode


def county_view(root, cid):
    path, data = county.replay(root, cid)
    items, mode = data["items"], data["mode"]
    body = f'<nav><a href="manifest.json">Acquisition receipts</a><a href="results.json">Complete results</a></nav>'
    body += f'<p>Capture {cid} · County revision {data["revision"]} · {esc(data["created"])}</p>'
    if mode == "index":
        title = "County audit discovery"
        body += """<p>Published entity classes and report issuers are retained. This is a bounded catalog capture.
        A county filter can include authorities and development corporations. Select report URLs from this
        capture for acquisition.</p>"""
        body += f'<p>More OSC pages available · {esc(data["more_available"])}. Complete archive · False.</p>'
        body += table(["Item", "Publisher", "Entity classes", "Title", "Report URL"],
                      ((n, i["publisher"], i["classes"], i["title"], i["url"]) for n, i in enumerate(items)))
    elif mode == "reports":
        title = "Retained county audit reports"
        for n, i in enumerate(items):
            body += f"""<details id="item{n}"><summary>{n} · {esc(i['title'])}</summary><p>{esc(i['publisher'])}
            <br>Published · {esc(i['published'])}<br>Class · {esc(i['classes'])}
            <br>Original SHA-256 · {esc(i['source_sha'])}</p><p>{esc(i['body'])}</p>
            <a href="{esc(i['url'])}">Publisher source · opens online</a></details>"""
    elif mode == "documents":
        title = "County report page text"
        families = {i["family"] for i in items}
        body += f"""<p>{len(items)} nonblank PDF pages from {len(families)} report families.
        Extraction may omit scanned content. Inspect the PDF before relying on the wording or layout.
        Item numbers are stable within this capture.</p>"""
        for n, i in enumerate(items):
            body += f"""<details id="item{n}"><summary>Item {n} · PDF page {i['page']} · {esc(i['title'])}</summary>
            <p>{esc(i['publisher'])}<br>Original SHA-256 · {esc(i['source_sha'])}
            <br>Text SHA-256 · {esc(i['extracted'])}</p><p>{esc(i['body'])}</p>
            <a href="../../objects/{esc(i['source_sha'])}" download="retained-audit.pdf">Download retained PDF</a>
            <a href="{esc(i['url'])}">Publisher PDF · opens online</a></details>"""
    elif mode == "crossref":
        title = "County and state contract references"
        body += """<p>These are literal references in the selected page text. A short number or name can recur.
        Check entity, transaction, period and source lineage before interpreting a mention.
        Missing matches cover these extracted pages only.</p>"""
        for i in items:
            body += f"""<details><summary>{esc(i['payee'])} · {esc(i['short_number'])} · {len(i['mentions'])} page mentions</summary>
            <p>Full state ID {esc(i['contract'])} · {i['pages_searched']} pages searched
            <br>History status · {esc(i['history_status'])}</p>"""
            body += table(["Term", "PDF page", "Publisher", "Extract"],
                          ((m["term"], m["page"], m["publisher_id"], " / ".join(m["snippets"])) for m in i["mentions"]))
            body += "</details>"
    else:
        raise ValueError("Unknown county view")
    atomic(path/"results.json", encode(data), replace=True)
    page(path/"review.html", title, body, section="County audit records", workspace=root)
    print("County", cid, "·", mode, "·", len(items), "items ·", path/"review.html")
    return path


def county_search(root, cid, query):
    if not 4 <= len(query) <= 120:
        raise ValueError("Use a literal search of 4–120 characters")
    path, data = county.replay(root, cid)
    if data["mode"] not in ("index", "reports", "documents"):
        raise ValueError("Choose a county index, report library or extracted pages")
    found = []
    for n, i in enumerate(data["items"]):
        hits = snippets(i.get("body") or i["title"], query)
        if hits:
            found.append(dict(item=n, url=i["url"], page=i.get("page"), title=i["title"],
                              publisher=i["publisher"], source_sha=i.get("source_sha", i.get("index_source")),
                              snippets=hits))
    result = dict(capture=cid, query=query, items=found)
    atomic(path/"search.json", encode(result), replace=True)
    body = table(["Item", "PDF page", "Publisher", "Report", "Extract"],
                 ((i["item"], i["page"], i["publisher"], i["title"], " / ".join(i["snippets"])) for i in found))
    page(path/"search.html", "County audit search", body, section="County audit records", workspace=root)
    print(len(found), "matches ·", path/"search.html")


def claim_view(root, cid):
    path, data = evidence.replay(root, cid)
    body = f"""<nav><a href="manifest.json">Claim record</a><a href="results.json">Evidence and history</a></nav>
    <p>{esc(data['statement'])}</p><p>Entity or program · {esc(data['entity'])}
    <br>Period · {esc(data['period']['start'])} through {esc(data['period']['end'])}</p>
    <section><h2>What has been documented</h2>
    <p>{len(data['items'])} evidence links · {data['distinct_originals']} original objects ·
    {data['source_families']} source families · {data['publishers']} publisher identities.
    These counts describe the retained material. They do not establish independence or a probability of fraud.</p>"""
    body += table(["Evidence position", "Links"], ((words(k),v) for k,v in data["stances"].items()))
    body += "<h3>Review gaps</h3>" + table(["Assessment", "Items needing review"],
                                          ((words(k),v) for k,v in data["review_gaps"].items()))
    body += "</section><section><h2>Acquisition questions</h2><ul>"
    body += "".join("<li>"+esc(q)+"</li>" for q in data["questions"]) + "</ul></section>"
    for item in data["items"]:
        c=item["citation"]
        body += f"""<details id="e{item['id']}" open><summary>{esc(words(item['stance']))} ·
        {esc(c['publisher'])} · {esc(words(item['authorship']))}</summary>
        <blockquote>{esc(item['quote'])}</blockquote><p>{esc(item['note'])}</p>
        <p>Evidence ID {item['id']}<br>Original SHA-256 {esc(c['object'])}
        <br>Source family {esc(c['family'])}<br>Locator {esc(c['locator'])}
        <br>Occurrences in selected item {item['occurrences']}</p>"""
        body += table(["Dimension", "Recorded assessment", "Reason"],
                      ((words(k), words(v["status"]), v["reason"]) for k,v in item["assessments"].items()))
        ref=item["reference"]
        if ref["kind"] in ("county", "oversight"):
            view = root/ref["kind"]/ref["capture"]/"review.html"
            target = "manifest.json"
            if view.is_file():
                target = "review.html"
                if f'id="item{ref["item"]}"'.encode() in view.read_bytes():
                    target += f'#item{ref["item"]}'
            body += f'<p><a href="../../{ref["kind"]}/{ref["capture"]}/{target}">Retained source record</a></p>'
        suffix = "pdf" if c["locator"].get("pdf_page") else "zip" if ref["kind"] == "payment" else "html"
        body += f'<p><a href="../../objects/{esc(c["object"])}" download="retained-source.{suffix}">Download retained original</a></p>'
        body += "</details>"
    body += "<section><h2>Append-only review history</h2>"
    body += table(["Recorded", "Event", "Authorship", "Position", "Note"],
                  ((e["recorded"], e["type"], e["authorship"], e["stance"], e["note"]) for e in data["events"]))
    body += "</section>"
    atomic(path/"results.json", encode(data), replace=True)
    page(path/"review.html", "Evidence review", body, section="Evidence and acquisition", workspace=root)
    print("Claim", cid, "·", len(data["items"]), "citations ·", path/"review.html")
    return path
