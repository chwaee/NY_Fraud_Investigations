"""Offline workbench views built from verified inventory and search results."""
import json

from . import VERSION
from .html_report import esc, link, page, stamp, table, words


def _overview(root, inventory):
    sections = (
        ("collection", "Collection gaps"),
        ("evidence", "Evidence reviews"),
        ("captures", "Capture inventory"),
        ("health", "Checks and limitations"),
    )
    metrics = (
        (len(inventory["captures"]), "saved captures"),
        (inventory["pdf_pages"], "original PDF pages with text"),
        (len(inventory["claims"]), "claims"),
        (len(inventory["issues"]), "items needing repair"),
    )
    navigation = "".join(link("#" + anchor, label) for anchor, label in sections)
    cards = "".join(
        f'<section><strong>{value:,}</strong><span>{esc(label)}</span></section>'
        for value, label in metrics
    )
    saved_search = (
        link("workbench/search.html", "Last saved search")
        if (root / "workbench/search.html").is_file() else ""
    )
    return f"""
    <p class="lede">A local view of retained records, collection gaps and evidence reviews.</p>
    <p class="meta">Generated {stamp(inventory['generated'])} · Software {esc(VERSION)} · No network or model calls</p>
    <nav aria-label="Workbench sections">{navigation}</nav>
    <div class="metrics">{cards}</div>
    <section><h2>Search retained audit text</h2>
    <p>Search county and state audit summaries and PDF page text together.
    Identical original and extraction locators appear once, with every capture reference retained.
    Matching text supplies a citation candidate requiring review.</p>
    <pre><code>python3 -m nyfi library-find --query-file private/query.txt</code></pre>
    {saved_search}</section>"""


def _pending_reports(discovery):
    pending = [entry for entry in discovery if not entry["retained_snapshot"]]
    if not pending:
        return ""
    parts = [f"""
        <details><summary>Catalog entries awaiting report capture · {len(pending)}</summary>
        <p>Select report URLs through the documented county-capture or audit-capture workflow.
        Collection is a separate, explicit network action.</p>"""]
    for entry in pending[:100]:
        reference = entry["references"][0]
        receipt = f"{reference['kind']}/{reference['capture']}/manifest.json"
        parts.append(f"""
            <p>{esc(reference['title'])} · {esc(reference['publisher'])}<br>
            Entity classes · {esc(reference['classes'])}<br>
            {link(receipt, 'Saved catalog receipt')}<br><code>{esc(entry['url'])}</code></p>""")
    if len(pending) > 100:
        parts.append("<p>First 100 entries shown. The machine-readable inventory contains every catalog reference.</p>")
    return "".join(parts) + "</details>"


def _report_card(report):
    receipt = f"{report['kind']}/{report['library']}/manifest.json"
    acquisition = ""
    if report["pending"]:
        command = "county-documents" if report["kind"] == "county" else "audit-documents"
        acquisition = f"""
            <p>Optional acquisition command. It may contact the publisher.</p>
            <pre><code>python3 -m nyfi {command} --library {report['library']}</code></pre>"""
    elif not report["attachments"]:
        acquisition = (
            "<p>No attachment links were recognized in this retained summary. "
            "Inspect the source and source layout before collecting further material.</p>"
        )
    attachments = table(
        ["Expected PDF", "Text versions", "Retained in report capture", "Nonblank page counts"],
        (
            (
                attachment["url"], len(attachment["versions"]), attachment["retained_in_library"],
                ", ".join(str(version["text_pages"]) for version in attachment["versions"]) or "Pending",
            )
            for attachment in report["attachments"]
        ),
    )
    return f"""
        <details><summary>{esc(words(report['status']))} · {esc(report['title'])}</summary>
        <p>{esc(report['publisher'])} · {report['pending']} PDFs without saved text ·
        {report['empty_segments']} extractor page segments without text.</p>
        <p>Published · {esc(report['published'])}<br>Report captured · {stamp(report['captured'])}<br>
        Entity classes · {esc(report['classes'])}</p>
        {link(receipt, 'Report receipt')}{acquisition}{attachments}</details>"""


def _collection_section(inventory):
    discovery = inventory["discovery"]
    pending = sum(not entry["retained_snapshot"] for entry in discovery)
    reports = sorted(
        inventory["queue"],
        key=lambda report: (report["status"] == "text_available", report["title"], report["library"]),
    )
    cards = "".join(_report_card(report) for report in reports)
    if not reports:
        cards = "<p>No retained report libraries are available. Begin with the county or state audit catalog workflow.</p>"
    return f"""
        <section id="collection"><h2>Collection gaps</h2>
        <p>These are acquisition tasks, without any ranking of culpability.
        A complete extraction still requires inspection for scans, tables, responses and attachments.</p>
        <p>{len(discovery)} distinct catalog links · {pending} without a verified retained report snapshot.
        Catalog coverage is partial. An existing snapshot can predate a source revision.</p>
        {_pending_reports(discovery)}{cards}</section>"""


def _claim_card(root, claim):
    folder = root / "claims" / claim["id"]
    filename = "review.html" if (folder / "review.html").is_file() else "manifest.json"
    target = f"claims/{claim['id']}/{filename}"
    gaps = table(
        ["Review gap", "Citation count"],
        ((words(dimension), count) for dimension, count in claim["review_gaps"].items()),
    )
    positions = table(
        ["Position", "Citation count"],
        ((words(stance), count) for stance, count in claim["stances"].items()),
    )
    return f"""
        <details><summary>{esc(claim['statement'])}</summary>
        <p>{esc(claim['entity'])} · {claim['items']} citations · {claim['source_families']} source families ·
        {claim['questions']} acquisition questions.</p>
        {link(target, 'Open evidence record')}{gaps}{positions}</details>"""


def _evidence_section(root, claims):
    cards = "".join(_claim_card(root, claim) for claim in claims)
    if not claims:
        cards = "<p>No private claims have been recorded. Use claim-create when you have a bounded statement to examine.</p>"
    return f"""
        <section id="evidence"><h2>Evidence reviews</h2>
        <p>Review gaps remain separate by dimension. Authorship labels are self-reported.
        These counts supply no confidence percentage.</p>{cards}</section>"""


def _capture_row(capture):
    links = link(capture["receipt"], "Receipt") if capture.get("receipt") else ""
    links += "".join(" &nbsp; " + link(view, "Offline report") for view in capture["views"])
    return f"""
        <p><code>{esc(capture['id'])}</code> · {esc(words(capture['mode'] or 'unknown'))} ·
        {stamp(capture['created'])} · {esc(words(capture['status']))}<br>{links}</p>"""


def _captures_section(captures, kinds):
    parts = ["""
        <section id="captures"><h2>Capture inventory</h2>
        <p>Capture dates describe local acquisition, and do not establish source publication or transaction dates.
        Source records remain separate.</p>"""]
    for kind in kinds:
        rows = [capture for capture in captures if capture["kind"] == kind]
        if not rows:
            continue
        rows.sort(key=lambda capture: (capture["created"] or "", capture["id"]), reverse=True)
        parts.append(f"<details><summary>{esc(words(kind))} · {len(rows)}</summary>")
        parts.extend(_capture_row(capture) for capture in rows)
        parts.append("</details>")
    return "".join(parts) + "</section>"


def _health_section(inventory):
    attempts = table(["Acquisition attempt outcome", "Count"], sorted(inventory["attempts"].items()))
    failures = table(
        ["Collection", "Capture or receipt", "Failure", "Detail"],
        ((issue["kind"], issue["capture"], issue["error"], issue["message"]) for issue in inventory["issues"]),
    )
    return f"""
        <section id="health"><h2>Checks and limitations</h2>
        <p>Manifest verification covers the receipt identity. Source text verification additionally replays selected audit
        captures against retained objects. Evidence and checkpoint verification cover their recorded scope.
        Other comparisons and annual payment indexes are not replayed by this workbench.
        A payment citation verifies and reads its existing payment index without rebuilding it.</p>
        <pre><code>python3 -m nyfi verify</code></pre>
        <p>Use full verification before relying on a capture or after restoring a backup.
        An absent entire capture or uncheckpointed history tail requires a separately protected inventory to detect.</p>
        <p>Local PDF extractor available · {esc(inventory['pdftotext_available'])}.
        Searching saved text does not require it.</p>{attempts}{failures}
        <p>Repair affected captures using trusted backups and inspect receipts.
        Original objects are never repaired or overwritten by this command.</p>
        {link('workbench/inventory.json', 'Machine-readable inventory')}</section>"""


def render_inventory(root, inventory, kinds):
    body = "".join((
        _overview(root, inventory),
        _collection_section(inventory),
        _evidence_section(root, inventory["claims"]),
        _captures_section(inventory["captures"], kinds),
        _health_section(inventory),
    ))
    page(root / "index.html", "Research workbench", body, section="Local workspace")


def _search_reference(reference):
    receipt = f"../{reference['kind']}/{reference['capture']}/manifest.json"
    locator = json.dumps({key: reference[key] for key in ("kind", "capture", "item")})
    return f"""
        <p>{link(receipt, 'Capture receipt')} · {esc(reference['title'])} ·
        Item {reference['item']} · {esc(reference['publisher'])}<br><code>{esc(locator)}</code></p>"""


def _search_card(item):
    first = item["references"][0]
    location = "PDF page " + str(item["page"]) if item["page"] else "Report summary"
    suffix = "pdf" if item["page"] else "html"
    excerpts = "".join(f"<blockquote>{esc(excerpt)}</blockquote>" for excerpt in item["snippets"])
    references = "".join(_search_reference(reference) for reference in item["references"])
    return f"""
        <section><h2>{esc(first['title'])}</h2>
        <p>{esc(first['publisher'])} · {location} · Literal occurrences {item['occurrences']}.</p>{excerpts}
        <p>Original SHA-256 <code>{item['object']}</code><br>
        Extracted text SHA-256 <code>{esc(item['extraction'])}</code></p>
        <p><a href="../objects/{item['object']}" download="retained-source.{suffix}">Download retained original</a></p>
        <details><summary>All retained capture references</summary>{references}</details></section>"""


def _partial_search(result):
    if not result["partial"]:
        return ""
    failures = table(
        ["Collection", "Omitted capture", "Failure"],
        ((issue["kind"], issue["capture"], issue["error"]) for issue in result["omitted"]),
    )
    return f"""
        <section class="warning"><h2>Partial search</h2>
        <p>{len(result['omitted'])} captures were omitted because they need repair.
        The matching count excludes those captures. Inspect the workbench before interpreting an absence.</p>
        {failures}</section>"""


def render_search(root, result):
    more = ""
    if result["more"]:
        offset = result["offset"] + result["limit"]
        more = f'<p>More results are available. Repeat the command with <code>--offset {offset}</code>.</p>'
    cards = "".join(_search_card(item) for item in result["items"])
    if not result["items"]:
        cards = """
            <section><h2>No results in this page</h2>
            <p>Check the phrase, offset, collection scope and acquisition gaps.
            A missing text match does not establish clearance.</p></section>"""
    body = f"""
        <p class="lede">Literal phrase {esc(result['query'])}.</p>
        <p>{result['searched']} unique retained text units searched · {result['total']} matching units ·
        {len(result['items'])} displayed from offset {result['offset']}.</p>
        <p class="meta">Generated {stamp(result['generated'])} · Collection {esc(result['kind'])} · Software {esc(VERSION)}</p>
        <nav aria-label="Search files">{link('search.json', 'Search scope and results')}</nav>
        <p>Scope includes saved county and state audit summaries and extracted PDF pages. Catalog titles, analyst notes,
        payment lines and unextracted scans are outside this search. Missing matches apply to this retained text only.</p>
        {_partial_search(result)}{more}{cards}"""
    page(root / "workbench/search.html", "Retained audit text search", body,
         section="Local workspace", workspace=root)
