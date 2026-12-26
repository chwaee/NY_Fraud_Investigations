"""Verified local inventory and literal search over retained audit text."""
from collections import Counter
import json
import re
import shutil
import sqlite3

from . import VERSION, county, evidence, oversight, workbench_report
from .html_report import link as link, stamp as stamp
from .rules import clean
from .store import atomic, digest, encode, get, load_capture, now

KINDS = (
    "runs", "catalogs", "checks", "ledgers", "state_checks", "oversight", "county",
    "claims", "claim_checkpoints", "projects",
)
TEXT_MODES = {"county": ("reports", "documents"), "oversight": ("audits", "audit_documents")}
INDEX_MODES = {"county": "index", "oversight": "audit_index"}
DATA_ERRORS = (ValueError, OSError, KeyError, TypeError, IndexError, UnicodeError, sqlite3.Error)


def source_reference(kind, cid, n, item, parent=None):
    family = item.get("family", item["url"])
    title = item.get("title", item["url"].rsplit("/", 1)[-1])
    if parent:
        family, title = parent["url"], parent["title"]
    metadata = parent or item
    return dict(
        kind=kind, capture=cid, item=n, family=family, title=title,
        publisher=metadata.get("publisher", "New York State Comptroller"),
        publisher_id=metadata.get("publisher_id", "osc"), classes=metadata.get("classes"),
        url=item["url"], published=metadata.get("published", metadata.get("issued")),
    )


def _collection_status(attachments, pending, empty_segments):
    if not attachments:
        return "attachment_links_missing"
    if pending:
        return "pdf_text_pending"
    if empty_segments:
        return "inspect_extraction"
    return "text_available"


class _WorkspaceCatalog:
    def __init__(self, root):
        self.root = root
        self.captures = []
        self.issues = []
        self.texts = {}
        self.libraries = []
        self.catalogs = []
        self.extractions = {}
        self.claims = []

    def add_capture(self, kind, folder):
        capture = folder.name
        row = dict(kind=kind, id=capture, created=None, mode=None, version=None,
                   status="needs_repair", views=[])
        self.captures.append(row)
        try:
            manifest = self._read_manifest(kind, folder, row)
            mode = row["mode"]
            if kind in TEXT_MODES and mode in (*TEXT_MODES[kind], INDEX_MODES[kind]):
                self._read_audits(kind, capture, manifest, row)
            elif kind == "claims":
                self._read_claim(capture)
                row["status"] = "evidence_verified"
            elif kind == "claim_checkpoints":
                evidence.verify_checkpoint(self.root, capture)
                row["status"] = "checkpoint_verified"
        except DATA_ERRORS as error:
            row["status"] = "needs_repair"
            self._record_issue(kind, capture, error)

    def _record_issue(self, kind, capture, error):
        self.issues.append(dict(
            kind=kind, capture=capture, error=type(error).__name__, message=str(error),
            search_blocking=kind in TEXT_MODES,
        ))

    def _read_manifest(self, kind, folder, row):
        if folder.is_symlink() or (folder / "manifest.json").is_symlink():
            raise ValueError("A capture directory or manifest is a symbolic link")
        _, manifest = load_capture(self.root, kind, folder.name)
        options = manifest["options"]
        if (not isinstance(options, dict) or not isinstance(manifest["sources"], dict)
                or not all(isinstance(manifest[key], str) for key in ("created", "version"))):
            raise ValueError("Unrecognized capture metadata")
        mode = options.get("mode", kind)
        if not isinstance(mode, str) or not mode:
            raise ValueError("Unrecognized capture mode")
        views = [
            f"{kind}/{folder.name}/{name}"
            for name in ("review.html", "index.html")
            if (folder / name).is_file() and not (folder / name).is_symlink()
        ]
        row.update(created=manifest["created"], mode=mode, version=manifest["version"],
                   status="manifest_verified", receipt=f"{kind}/{folder.name}/manifest.json", views=views)
        return manifest

    def _read_claim(self, capture):
        data = evidence.verify(self.root, capture)
        self.claims.append(dict(
            id=capture, statement=data["statement"], entity=data["entity"],
            items=len(data["items"]), review_gaps=data["review_gaps"],
            questions=len(data["questions"]), stances=data["stances"], source_families=data["source_families"],
        ))

    def _read_audits(self, kind, capture, manifest, row):
        verify = county.verify if kind == "county" else oversight.verify
        data = verify(self.root, capture)
        row["status"] = "source_text_verified"
        if row["mode"] == INDEX_MODES[kind]:
            self.catalogs.extend(
                source_reference(kind, capture, number, item)
                for number, item in enumerate(data["items"])
            )
            return
        parents = {}
        if row["mode"] == TEXT_MODES[kind][0]:
            self.libraries.append((kind, capture, data["items"], manifest["created"]))
        else:
            parents = self._document_parents(kind, manifest["options"]["library"])
            self._read_extractions(kind, capture, manifest)
        self._read_text(kind, capture, data, parents)

    def _document_parents(self, kind, library):
        if kind == "county":
            _, data = county.replay(self.root, library)
        else:
            _, data = oversight.replay(self.root, library, allow_build=False)
        parents = {}
        for item in data["items"]:
            for url in item["pdfs"]:
                if url in parents:
                    raise ValueError("A PDF has ambiguous report parents. Inspect its source lineage.")
                parents[url] = item
        return parents

    def _read_extractions(self, kind, capture, manifest):
        library = manifest["options"]["library"]
        for receipt in manifest["sources"].values():
            raw = get(self.root, receipt["extracted"]).decode("utf-8")
            segments = raw.split("\f")
            if len(segments) > 1 and not clean(segments[-1]):
                segments.pop()  # A terminal form feed does not add a PDF page.
            variant = dict(
                object=receipt["sha256"], extraction=receipt["extracted"], captures=[capture],
                text_pages=sum(bool(clean(segment)) for segment in segments),
                empty_segments=sum(not clean(segment) for segment in segments),
            )
            versions = self.extractions.setdefault((kind, library, receipt["url"]), {})
            key = (variant["object"], variant["extraction"])
            if key in versions:
                versions[key]["captures"].append(capture)
            else:
                versions[key] = variant

    def _read_text(self, kind, capture, data, parents):
        for number, item in enumerate(data["items"]):
            if not clean(item.get("body")):
                continue
            parent = parents[item["url"]] if data["mode"] == "audit_documents" else None
            reference = source_reference(kind, capture, number, item, parent)
            key = (item.get("source_sha", item.get("source")), item.get("extracted"), item.get("page"))
            document = self.texts.setdefault(key, dict(
                id=digest(encode(key))[:16], object=key[0], extraction=key[1], page=key[2],
                body=item["body"], references=[],
            ))
            if clean(document["body"]) != clean(item["body"]):
                raise ValueError("One source locator has inconsistent extracted text")
            document["references"].append(reference)

    def _retained_documents(self, failed):
        documents = []
        for document in self.texts.values():
            document["references"] = [
                reference for reference in document["references"]
                if (reference["kind"], reference["capture"]) not in failed
            ]
            if document["references"]:
                documents.append(document)
        return documents

    def _attachments(self, kind, capture, item, failed):
        attachments = []
        for url in item["pdfs"]:
            versions = []
            for variant in self.extractions.get((kind, capture, url), {}).values():
                valid = [source for source in variant["captures"] if (kind, source) not in failed]
                if valid:
                    versions.append(dict(variant, captures=valid))
            attachments.append(dict(url=url, versions=versions,
                                    retained_in_library=item.get("format") == "pdf"))
        return attachments

    def _collection_queue(self, failed):
        queue, retained_urls = [], set()
        for kind, capture, items, captured in self.libraries:
            if (kind, capture) in failed:
                continue
            for number, item in enumerate(items):
                retained_urls.add(item["url"])
                attachments = self._attachments(kind, capture, item, failed)
                pending = sum(not attachment["versions"] for attachment in attachments)
                empty = sum(version["empty_segments"] for attachment in attachments
                            for version in attachment["versions"])
                queue.append(dict(
                    kind=kind, library=capture, item=number, title=item["title"], url=item["url"],
                    publisher=item.get("publisher", "New York State Comptroller"),
                    published=item.get("published", item.get("issued")), captured=captured,
                    classes=item.get("classes"), status=_collection_status(attachments, pending, empty),
                    pending=pending, empty_segments=empty, attachments=attachments,
                ))
        return queue, retained_urls

    def _discovery(self, failed, retained_urls):
        discovery = {}
        for reference in self.catalogs:
            if (reference["kind"], reference["capture"]) not in failed:
                discovery.setdefault(reference["url"], []).append(reference)
        return [
            dict(url=url, references=references, retained_snapshot=url in retained_urls)
            for url, references in sorted(discovery.items())
        ]

    def _acquisition_attempts(self):
        attempts = Counter()
        for path in sorted((self.root / "acquisitions").glob("*.json")):
            try:
                county.verify_attempt(self.root, path.stem)
                event = json.loads(path.read_bytes())
                if (event["outcome"] not in ("accepted", "held", "http_error", "transport_error")
                        or type(event["attempt"]) is not int or not 1 <= event["attempt"] <= 3):
                    raise ValueError("Unrecognized acquisition attempt fields")
                attempts[event["outcome"]] += 1
            except DATA_ERRORS as error:
                self._record_issue("acquisitions", path.stem, error)
        return dict(attempts)

    def snapshot(self):
        # Failed captures contribute neither search text nor acquisition coverage.
        failed = {(issue["kind"], issue["capture"]) for issue in self.issues}
        documents = self._retained_documents(failed)
        queue, retained_urls = self._collection_queue(failed)
        discovery = self._discovery(failed, retained_urls)
        attempts = self._acquisition_attempts()
        return dict(
            version=VERSION, generated=now(), captures=self.captures, documents=documents,
            claims=self.claims, queue=queue, issues=self.issues, attempts=attempts,
            discovery=discovery, pdftotext_available=shutil.which("pdftotext") is not None,
        )


def collect(root):
    """Read retained data without network requests or changes to source captures."""
    catalog = _WorkspaceCatalog(root)
    for kind in KINDS:
        for folder in sorted((root / kind).glob("*")):
            if folder.is_dir() or folder.is_symlink():
                catalog.add_capture(kind, folder)
    return catalog.snapshot()


def search(data, query, limit=50, offset=0, kind="all", allow_partial=False):
    if not isinstance(query, str):
        raise ValueError("Use a literal text query")
    query = clean(query)
    if not 4 <= len(query) <= 120 or type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("Use a literal query of 4–120 characters and a limit of 1–200")
    if type(offset) is not int or not 0 <= offset <= 10000000 or kind not in ("all", *TEXT_MODES):
        raise ValueError("Choose a supported collection and a bounded offset")
    omitted = [issue for issue in data["issues"] if issue["search_blocking"] and kind in ("all", issue["kind"])]
    if omitted and not allow_partial:
        raise ValueError("Audit captures need repair. Run workbench to inspect them, or explicitly use --allow-partial.")
    pattern = re.compile(r"(?<!\w)" + re.escape(query) + r"(?!\w)", re.I)
    matches, searched = [], 0
    for document in data["documents"]:
        references = [reference for reference in document["references"] if kind in ("all", reference["kind"])]
        if not references:
            continue
        searched += 1
        text = clean(document["body"])
        count, excerpts = 0, []
        for match in pattern.finditer(text):
            count += 1
            if len(excerpts) < 3:
                excerpts.append(text[max(0, match.start() - 100):match.end() + 150])
        if count:
            matches.append(dict(
                id=document["id"], object=document["object"], extraction=document["extraction"],
                page=document["page"], references=references, occurrences=count, snippets=excerpts,
            ))
    matches.sort(key=lambda item: (item["object"], item["extraction"] or "", item["page"] or 0))
    return dict(
        version=VERSION, generated=data["generated"], query=query, kind=kind,
        searched=searched, total=len(matches), offset=offset, limit=limit,
        more=offset + limit < len(matches), partial=bool(omitted), omitted=omitted,
        items=matches[offset:offset + limit],
    )


def write_private(root, relative, content):
    if (root / "workbench").is_symlink():
        raise ValueError("The workbench output directory cannot be a symbolic link")
    atomic(root / relative, content, replace=True)


def build(root):
    data = collect(root)
    inventory = {key: value for key, value in data.items() if key != "documents"}
    pages = [document for document in data["documents"] if document["page"] is not None]
    inventory.update(
        text_units=len(data["documents"]),
        pdf_pages=len({(document["object"], document["page"]) for document in pages}),
        pdf_page_versions=len(pages),
    )
    write_private(root, "workbench/inventory.json", encode(inventory))
    workbench_report.render_inventory(root, inventory, KINDS)
    print("Workbench ·", len(data["captures"]), "captures ·", len(data["issues"]),
          "items needing repair ·", root / "index.html")
    return inventory


def find(root, query, limit=50, offset=0, kind="all", allow_partial=False):
    result = search(collect(root), query, limit, offset, kind, allow_partial)
    write_private(root, "workbench/search.json", encode(result))
    workbench_report.render_search(root, result)
    print("Library search ·", result["total"], "matching text units ·",
          "partial" if result["partial"] else "selected scope", "·", root / "workbench/search.html")
    return result
