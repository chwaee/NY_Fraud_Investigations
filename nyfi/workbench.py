"""Disposable offline navigation, acquisition gaps and verified audit text search."""
from collections import Counter
from datetime import datetime, timezone
import json
import re
import shutil
import sqlite3

from . import VERSION, county, evidence, oversight
from .rules import clean
from .state_report import esc, page, table, words
from .store import atomic, digest, encode, get, load_capture, now

KINDS = ("runs", "catalogs", "checks", "ledgers", "state_checks", "oversight", "county",
         "claims", "claim_checkpoints")
TEXT_MODES = {"county": ("reports", "documents"), "oversight": ("audits", "audit_documents")}
INDEX_MODES = {"county": "index", "oversight": "audit_index"}
DATA_ERRORS = (ValueError, OSError, KeyError, TypeError, IndexError, UnicodeError, sqlite3.Error)


def link(path, label):
    return f'<a href="{esc(path)}">{esc(label)}</a>'


def stamp(value):
    """Format timezone-aware capture timestamps without altering their retained values."""
    if not isinstance(value, str):
        return esc(value)
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return esc(value)
    if dt.tzinfo is None:
        return esc(value)
    label = dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    return f'<time datetime="{esc(value)}">{esc(label)}</time>'


def source_reference(kind, cid, n, item, parent=None):
    family = item.get("family", item["url"])
    title = item.get("title", item["url"].rsplit("/", 1)[-1])
    if parent:
        family, title = parent["url"], parent["title"]
    metadata = parent or item
    return dict(kind=kind, capture=cid, item=n, family=family, title=title,
                publisher=metadata.get("publisher", "New York State Comptroller"),
                publisher_id=metadata.get("publisher_id", "osc"), classes=metadata.get("classes"),
                url=item["url"], published=metadata.get("published", metadata.get("issued")))


def collect(root):
    """Read retained data without creating indexes, contacting sources or changing captures."""
    captures, issues, texts, libraries, catalogs, extractions, claims = [], [], {}, [], [], {}, []
    for kind in KINDS:
        for folder in sorted((root/kind).glob("*")):
            if not folder.is_dir() and not folder.is_symlink():
                continue
            cid = folder.name
            row = dict(kind=kind, id=cid, created=None, mode=None, version=None,
                       status="needs_repair", views=[])
            captures.append(row)
            try:
                if folder.is_symlink() or (folder/"manifest.json").is_symlink():
                    raise ValueError("A capture directory or manifest is a symbolic link")
                _, manifest = load_capture(root, kind, cid)
                opt = manifest["options"]
                if (not isinstance(opt, dict) or not isinstance(manifest["sources"], dict)
                        or not all(isinstance(manifest[k], str) for k in ("created", "version"))):
                    raise ValueError("Unrecognized capture metadata")
                mode = opt.get("mode", kind)
                if not isinstance(mode, str) or not mode:
                    raise ValueError("Unrecognized capture mode")
                row.update(created=manifest["created"], mode=mode, version=manifest["version"],
                           status="manifest_verified", receipt=f"{kind}/{cid}/manifest.json",
                           views=[f"{kind}/{cid}/{name}" for name in ("review.html", "index.html")
                                  if (folder/name).is_file() and not (folder/name).is_symlink()])
                data = None
                if kind in TEXT_MODES and mode in (*TEXT_MODES[kind], INDEX_MODES[kind]):
                    data = county.verify(root, cid) if kind == "county" else oversight.verify(root, cid)
                    row["status"] = "source_text_verified"
                elif kind == "claims":
                    data = evidence.verify(root, cid)
                    claims.append(dict(id=cid, statement=data["statement"], entity=data["entity"],
                                       items=len(data["items"]), review_gaps=data["review_gaps"],
                                       questions=len(data["questions"]), stances=data["stances"],
                                       source_families=data["source_families"]))
                    row["status"] = "evidence_verified"
                elif kind == "claim_checkpoints":
                    evidence.verify_checkpoint(root, cid)
                    row["status"] = "checkpoint_verified"
                if data is None or kind not in TEXT_MODES:
                    continue
                if mode == INDEX_MODES[kind]:
                    catalogs.extend(source_reference(kind, cid, n, item)
                                    for n, item in enumerate(data["items"]))
                    continue
                if mode == TEXT_MODES[kind][0]:
                    libraries.append((kind, cid, data["items"], manifest["created"]))
                else:
                    library = opt["library"]
                    parent = (county.replay(root, library)[1] if kind == "county"
                              else oversight.replay(root, library, allow_build=False)[1])
                    parents = {}
                    for item in parent["items"]:
                        for url in item["pdfs"]:
                            if url in parents:
                                raise ValueError("A PDF has ambiguous report parents. Inspect its source lineage.")
                            parents[url] = item
                    for receipt in manifest["sources"].values():
                        raw = get(root, receipt["extracted"]).decode("utf-8")
                        segments = raw.split("\f")
                        if len(segments) > 1 and not clean(segments[-1]):
                            segments.pop()  # The extractor's terminal form feed is not another page.
                        key = (kind, library, receipt["url"])
                        variant = dict(object=receipt["sha256"], extraction=receipt["extracted"], captures=[cid],
                                       text_pages=sum(bool(clean(s)) for s in segments),
                                       empty_segments=sum(not clean(s) for s in segments))
                        versions = extractions.setdefault(key, {})
                        version_key = (variant["object"], variant["extraction"])
                        if version_key in versions:
                            versions[version_key]["captures"].append(cid)
                        else:
                            versions[version_key] = variant
                for n, item in enumerate(data["items"]):
                    if not clean(item.get("body")):
                        continue  # A retained PDF without extracted text is an acquisition gap.
                    ref = source_reference(kind, cid, n, item,
                                           parents[item["url"]] if mode == "audit_documents" else None)
                    key = (item.get("source_sha", item.get("source")), item.get("extracted"), item.get("page"))
                    doc = texts.setdefault(key, dict(id=digest(encode(key))[:16], object=key[0],
                                           extraction=key[1], page=key[2], body=item["body"], references=[]))
                    if clean(doc["body"]) != clean(item["body"]):
                        raise ValueError("One source locator has inconsistent extracted text")
                    doc["references"].append(ref)
            except DATA_ERRORS as error:
                row["status"] = "needs_repair"
                issues.append(dict(kind=kind, capture=cid, error=type(error).__name__,
                                   message=str(error), search_blocking=kind in TEXT_MODES))

    # Discard every contribution from a capture that failed, including a partially parsed capture.
    failed = {(i["kind"], i["capture"]) for i in issues}
    documents = []
    for doc in texts.values():
        doc["references"] = [r for r in doc["references"] if (r["kind"], r["capture"]) not in failed]
        if doc["references"]:
            documents.append(doc)
    queue, retained_urls = [], set()
    for kind, cid, items, captured in libraries:
        if (kind, cid) in failed:
            continue
        for n, item in enumerate(items):
            retained_urls.add(item["url"])
            attachments = []
            for url in item["pdfs"]:
                versions = []
                for variant in extractions.get((kind, cid, url), {}).values():
                    valid = [c for c in variant["captures"] if (kind, c) not in failed]
                    if valid:
                        versions.append(dict(variant, captures=valid))
                attachments.append(dict(url=url, versions=versions,
                                        retained_in_library=item.get("format") == "pdf"))
            pending = sum(not a["versions"] for a in attachments)
            empty = sum(v["empty_segments"] for a in attachments for v in a["versions"])
            status = ("attachment_links_missing" if not attachments else "pdf_text_pending" if pending
                      else "inspect_extraction" if empty else "text_available")
            queue.append(dict(kind=kind, library=cid, item=n, title=item["title"], url=item["url"],
                              publisher=item.get("publisher", "New York State Comptroller"),
                              published=item.get("published", item.get("issued")), captured=captured,
                              classes=item.get("classes"),
                              status=status, pending=pending, empty_segments=empty, attachments=attachments))
    discovery = {}
    for ref in catalogs:
        if (ref["kind"], ref["capture"]) in failed:
            continue
        discovery.setdefault(ref["url"], []).append(ref)
    attempts = Counter()
    for file in sorted((root/"acquisitions").glob("*.json")):
        try:
            county.verify_attempt(root, file.stem)
            event = json.loads(file.read_bytes())
            if (event["outcome"] not in ("accepted", "held", "http_error", "transport_error")
                    or type(event["attempt"]) is not int or not 1 <= event["attempt"] <= 3):
                raise ValueError("Unrecognized acquisition attempt fields")
            attempts[event["outcome"]] += 1
        except DATA_ERRORS as error:
            issues.append(dict(kind="acquisitions", capture=file.stem, error=type(error).__name__,
                               message=str(error), search_blocking=False))
    return dict(version=VERSION, generated=now(), captures=captures, documents=documents,
                claims=claims, queue=queue, issues=issues, attempts=dict(attempts),
                discovery=[dict(url=url, references=refs, retained_snapshot=url in retained_urls)
                           for url, refs in sorted(discovery.items())],
                pdftotext_available=shutil.which("pdftotext") is not None)


def search(data, query, limit=50, offset=0, kind="all", allow_partial=False):
    if not isinstance(query, str):
        raise ValueError("Use a literal text query")
    query = clean(query)
    if not 4 <= len(query) <= 120 or type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("Use a literal query of 4–120 characters and a limit of 1–200")
    if type(offset) is not int or not 0 <= offset <= 10000000 or kind not in ("all", *TEXT_MODES):
        raise ValueError("Choose a supported collection and a bounded offset")
    omitted = [i for i in data["issues"] if i["search_blocking"] and kind in ("all", i["kind"])]
    if omitted and not allow_partial:
        raise ValueError("Audit captures need repair. Run workbench to inspect them, or explicitly use --allow-partial.")
    pattern = re.compile(r"(?<!\w)"+re.escape(query)+r"(?!\w)", re.I)
    matches, searched = [], 0
    for doc in data["documents"]:
        refs = [r for r in doc["references"] if kind in ("all", r["kind"])]
        if not refs:
            continue
        searched += 1
        text = clean(doc["body"])
        count, extracts = 0, []
        for match in pattern.finditer(text):
            count += 1
            if len(extracts) < 3:
                extracts.append(text[max(0, match.start()-100):match.end()+150])
        if count:
            matches.append(dict(id=doc["id"], object=doc["object"], extraction=doc["extraction"],
                                page=doc["page"], references=refs, occurrences=count, snippets=extracts))
    matches.sort(key=lambda i: (i["object"], i["extraction"] or "", i["page"] or 0))
    return dict(version=VERSION, generated=data["generated"], query=query, kind=kind,
                searched=searched, total=len(matches), offset=offset, limit=limit,
                more=offset+limit < len(matches), partial=bool(omitted), omitted=omitted,
                items=matches[offset:offset+limit])


def write_private(root, relative, content):
    if (root/"workbench").is_symlink():
        raise ValueError("The workbench output directory cannot be a symbolic link")
    atomic(root/relative, content, replace=True)


def build(root):
    data = collect(root)
    # Full source bodies belong in immutable objects, not another disposable inventory copy.
    inventory = {k: v for k, v in data.items() if k != "documents"}
    inventory["text_units"] = len(data["documents"])
    inventory["pdf_pages"] = len({(d["object"], d["page"]) for d in data["documents"] if d["page"] is not None})
    inventory["pdf_page_versions"] = sum(d["page"] is not None for d in data["documents"])
    write_private(root, "workbench/inventory.json", encode(inventory))
    body = f'<p class="lede">A local view of retained records, collection gaps and evidence reviews.</p>'
    body += f'<p class="meta">Generated {stamp(data["generated"])} · Software {esc(VERSION)} · No network or model calls</p>'
    body += '<nav aria-label="Workbench sections">' + ''.join(
        link('#'+anchor, label) for anchor, label in (("collection", "Collection gaps"), ("evidence", "Evidence reviews"),
                                                    ("captures", "Capture inventory"), ("health", "Checks and limitations"))) + '</nav>'
    body += '<div class="metrics">' + ''.join(f'<section><strong>{value:,}</strong><span>{esc(label)}</span></section>'
        for value, label in ((len(data["captures"]), "saved captures"), (inventory["pdf_pages"], "original PDF pages with text"),
                             (len(data["claims"]), "claims"), (len(data["issues"]), "items needing repair"))) + '</div>'
    body += '<section><h2>Search retained audit text</h2><p>Search county and state audit summaries and PDF page text together. '
    body += 'Identical original and extraction locators appear once, with every capture reference retained. '
    body += 'Matching text supplies a citation candidate requiring review.</p><pre><code>python3 -m nyfi library-find --query-file private/query.txt</code></pre>'
    if (root/"workbench/search.html").is_file():
        body += link("workbench/search.html", "Last saved search")
    body += '</section><section id="collection"><h2>Collection gaps</h2><p>These are acquisition tasks, without any ranking of culpability. '
    body += 'A complete extraction still requires inspection for scans, tables, responses and attachments.</p>'
    body += f'<p>{len(data["discovery"])} distinct catalog links · {sum(not d["retained_snapshot"] for d in data["discovery"])} '
    body += 'without a verified retained report snapshot. Catalog coverage is partial. An existing snapshot can predate a source revision.</p>'
    pending_reports = [d for d in data["discovery"] if not d["retained_snapshot"]]
    if pending_reports:
        body += f'<details><summary>Catalog entries awaiting report capture · {len(pending_reports)}</summary>'
        body += '<p>Select report URLs through the documented county-capture or audit-capture workflow. '
        body += 'Collection is a separate, explicit network action.</p>'
        for d in pending_reports[:100]:
            ref = d["references"][0]
            body += f'<p>{esc(ref["title"])} · {esc(ref["publisher"])}<br>Entity classes · {esc(ref["classes"])}<br>'
            body += link(f'{ref["kind"]}/{ref["capture"]}/manifest.json', "Saved catalog receipt")
            body += '<br><code>'+esc(d["url"])+'</code></p>'
        if len(pending_reports) > 100:
            body += '<p>First 100 entries shown. The machine-readable inventory contains every catalog reference.</p>'
        body += '</details>'
    for q in sorted(data["queue"], key=lambda r: (r["status"] == "text_available", r["title"], r["library"])):
        body += f'<details><summary>{esc(words(q["status"]))} · {esc(q["title"])}</summary>'
        body += f'<p>{esc(q["publisher"])} · {q["pending"]} PDFs without saved text · {q["empty_segments"]} extractor page segments without text.</p>'
        body += f'<p>Published · {esc(q["published"])}<br>Report captured · {stamp(q["captured"])}<br>Entity classes · {esc(q["classes"])}</p>'
        body += link(f'{q["kind"]}/{q["library"]}/manifest.json', "Report receipt")
        command = "county-documents" if q["kind"] == "county" else "audit-documents"
        if q["pending"]:
            body += f'<p>Optional acquisition command. It may contact the publisher.</p><pre><code>python3 -m nyfi {command} --library {q["library"]}</code></pre>'
        elif not q["attachments"]:
            body += '<p>No attachment links were recognized in this retained summary. Inspect the source and source layout before collecting further material.</p>'
        body += table(["Expected PDF", "Text versions", "Retained in report capture", "Nonblank page counts"],
                      ((a["url"], len(a["versions"]), a["retained_in_library"],
                        ", ".join(str(v["text_pages"]) for v in a["versions"]) or "Pending") for a in q["attachments"]))
        body += '</details>'
    if not data["queue"]:
        body += '<p>No retained report libraries are available. Begin with the county or state audit catalog workflow.</p>'
    body += '</section><section id="evidence"><h2>Evidence reviews</h2><p>Review gaps remain separate by dimension. '
    body += 'Authorship labels are self-reported. These counts supply no confidence percentage.</p>'
    for c in data["claims"]:
        body += f'<details><summary>{esc(c["statement"])}</summary><p>{esc(c["entity"])} · {c["items"]} citations · '
        body += f'{c["source_families"]} source families · {c["questions"]} acquisition questions.</p>'
        target = f'claims/{c["id"]}/review.html' if (root/"claims"/c["id"]/"review.html").is_file() else f'claims/{c["id"]}/manifest.json'
        body += link(target, "Open evidence record")
        body += table(["Review gap", "Citation count"], ((words(k), v) for k, v in c["review_gaps"].items()))
        body += table(["Position", "Citation count"], ((words(k), v) for k, v in c["stances"].items())) + '</details>'
    if not data["claims"]:
        body += '<p>No private claims have been recorded. Use claim-create when you have a bounded statement to examine.</p>'
    body += '</section><section id="captures"><h2>Capture inventory</h2><p>Capture dates describe local acquisition, '
    body += 'and do not establish source publication or transaction dates. Source records remain separate.</p>'
    for kind in KINDS:
        rows = [r for r in data["captures"] if r["kind"] == kind]
        if not rows:
            continue
        body += f'<details><summary>{esc(words(kind))} · {len(rows)}</summary>'
        for r in sorted(rows, key=lambda r: (r["created"] or "", r["id"]), reverse=True):
            body += f'<p><code>{esc(r["id"])}</code> · {esc(words(r["mode"] or "unknown"))} · {stamp(r["created"])} '
            body += f'· {esc(words(r["status"]))}<br>'
            if r.get("receipt"):
                body += link(r["receipt"], "Receipt")
            for view in r["views"]:
                body += ' &nbsp; ' + link(view, "Offline report")
            body += '</p>'
        body += '</details>'
    body += '</section><section id="health"><h2>Checks and limitations</h2>'
    body += '<p>Manifest verification covers the receipt identity. Source text verification additionally replays selected audit '
    body += 'captures against retained objects. Evidence and checkpoint verification cover their recorded scope. '
    body += 'Other comparisons and annual payment indexes are not replayed by this workbench. '
    body += 'A payment citation verifies and reads its existing payment index without rebuilding it.</p>'
    body += '<pre><code>python3 -m nyfi verify</code></pre><p>Use full verification before relying on a capture or after restoring a backup. '
    body += 'An absent entire capture or uncheckpointed history tail requires a separately protected inventory to detect.</p>'
    body += f'<p>Local PDF extractor available · {esc(data["pdftotext_available"])}. Searching saved text does not require it.</p>'
    body += table(["Acquisition attempt outcome", "Count"], sorted(data["attempts"].items()))
    body += table(["Collection", "Capture or receipt", "Failure", "Detail"],
                  ((i["kind"], i["capture"], i["error"], i["message"]) for i in data["issues"]))
    body += '<p>Repair affected captures using trusted backups and inspect receipts. Original objects are never repaired or overwritten by this command.</p>'
    body += link("workbench/inventory.json", "Machine-readable inventory") + '</section>'
    page(root/"index.html", "Research workbench", body, section="Local workspace")
    print("Workbench ·", len(data["captures"]), "captures ·", len(data["issues"]), "items needing repair ·", root/"index.html")
    return inventory


def find(root, query, limit=50, offset=0, kind="all", allow_partial=False):
    result = search(collect(root), query, limit, offset, kind, allow_partial)
    body = f'<p class="lede">Literal phrase {esc(result["query"])}.</p><p>{result["searched"]} unique retained text units searched · '
    body += f'{result["total"]} matching units · {len(result["items"])} displayed from offset {offset}.</p>'
    body += f'<p class="meta">Generated {stamp(result["generated"])} · Collection {esc(kind)} · Software {esc(VERSION)}</p>'
    body += '<nav aria-label="Search files">'+link("search.json", "Search scope and results")+'</nav>'
    body += '<p>Scope includes saved county and state audit summaries and extracted PDF pages. Catalog titles, analyst notes, '
    body += 'payment lines and unextracted scans are outside this search. Missing matches apply to this retained text only.</p>'
    if result["partial"]:
        body += f'<section class="warning"><h2>Partial search</h2><p>{len(result["omitted"])} captures were omitted because they need repair. '
        body += 'The matching count excludes those captures. Inspect the workbench before interpreting an absence.</p>'
        body += table(["Collection", "Omitted capture", "Failure"],
                      ((i["kind"], i["capture"], i["error"]) for i in result["omitted"]))+'</section>'
    if result["more"]:
        body += f'<p>More results are available. Repeat the command with <code>--offset {offset+limit}</code>.</p>'
    for item in result["items"]:
        first = item["references"][0]
        body += f'<section><h2>{esc(first["title"])}</h2><p>{esc(first["publisher"])} · '
        body += f'{"PDF page "+str(item["page"]) if item["page"] else "Report summary"} · Literal occurrences {item["occurrences"]}.</p>'
        body += ''.join('<blockquote>'+esc(s)+'</blockquote>' for s in item["snippets"])
        body += f'<p>Original SHA-256 <code>{item["object"]}</code><br>Extracted text SHA-256 <code>{esc(item["extraction"])}</code></p>'
        body += f'<p><a href="../objects/{item["object"]}" download="retained-source.{"pdf" if item["page"] else "html"}">Download retained original</a></p>'
        body += '<details><summary>All retained capture references</summary>'
        for ref in item["references"]:
            body += '<p>'+link(f'../{ref["kind"]}/{ref["capture"]}/manifest.json', "Capture receipt")
            body += f' · {esc(ref["title"])} · Item {ref["item"]} · {esc(ref["publisher"])}<br>'
            body += '<code>'+esc(json.dumps({k: ref[k] for k in ("kind", "capture", "item")}))+'</code></p>'
        body += '</details></section>'
    if not result["items"]:
        body += '<section><h2>No results in this page</h2><p>Check the phrase, offset, collection scope and acquisition gaps. '
        body += 'A missing text match does not establish clearance.</p></section>'
    write_private(root, "workbench/search.json", encode(result))
    # page() also writes atomically. Check the parent with write_private before using it.
    page(root/"workbench/search.html", "Retained audit text search", body, section="Local workspace", workspace=root)
    print("Library search ·", result["total"], "matching text units ·", "partial" if result["partial"] else "selected scope", "·", root/"workbench/search.html")
    return result
