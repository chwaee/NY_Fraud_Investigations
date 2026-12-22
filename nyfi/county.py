"""Bounded county audit discovery, original capture and offline text analysis."""
from pathlib import Path
import json
import re
import subprocess
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import Request, build_opener

from . import VERSION, state_checks
from .oversight import snippets
from .oversight_sources import Page, us_date
from .rules import clean
from .sources import NoRedirect
from .store import atomic, check_id, digest, encode, get, load_capture, now, put, save_capture

REVISION = 1
OSC = "https://www.osc.ny.gov"
OSC_INDEX = OSC + "/local-government/audits"
ERIE_INDEX = "https://www4.erie.gov/comptroller/audits-and-reviews"
SOURCES = {
    "osc": dict(publisher="New York State Comptroller", publisher_id="osc",
                jurisdiction="New York county-related entities"),
    "erie": dict(publisher="Erie County Comptroller", publisher_id="erie_comptroller",
                 jurisdiction="Erie County"),
}


def index_url(source, page=0):
    if source == "erie":
        if page:
            raise ValueError("Erie has a single audit index")
        return ERIE_INDEX
    if source != "osc" or not 0 <= page < 8:
        raise ValueError("Choose an approved county source and bounded page")
    return OSC_INDEX + "?" + urlencode({"field_lgsa_audits_type_target_id[86]": "86", "page": page})


def source_for(url):
    p = urlsplit(url)
    if p.scheme != "https" or p.fragment or p.username or p.password:
        raise ValueError("Use an approved public county source")
    if url == ERIE_INDEX:
        return "erie", "index"
    if p.netloc == "www.osc.ny.gov":
        if p.path == "/local-government/audits":
            q = parse_qs(p.query, keep_blank_values=True)
            if q.get("field_lgsa_audits_type_target_id[86]") != ["86"]:
                raise ValueError("County class filter required")
            n = q.get("page", ["0"])
            if (set(q) <= {"field_lgsa_audits_type_target_id[86]", "page"} and len(n) == 1
                    and n[0].isdigit() and 0 <= int(n[0]) < 8):
                return "osc", "index"
        if not p.query and re.fullmatch(r"/local-government/audits/county/\d{4}/\d{2}/\d{2}/[a-z0-9-]+", p.path):
            return "osc", "report"
        if not p.query and re.fullmatch(r"/files/local-government/audits/(?:\d{4}/)?pdf/[A-Za-z0-9_-]+\.pdf", p.path):
            return "osc", "pdf"
    if (p.netloc == "www4.erie.gov" and not p.query and
            re.fullmatch(r"/comptroller/sites/www4\.erie\.gov\.comptroller/files/[A-Za-z0-9_./% -]+\.pdf", p.path)
            and not any(s in p.path for s in ("..", "%2e", "%2E", "%2f", "%2F"))):
        return "erie", "pdf"
    raise ValueError("Unsupported county audit URL")


def fetch(root, url):
    source, kind = source_for(url)
    limit = 15_000_000 if kind == "pdf" else 3_000_000
    req = Request(url, headers={"User-Agent": f"NYFI/{VERSION} public records research"})
    for attempt in range(3):
        try:
            with build_opener(NoRedirect).open(req, timeout=60) as r:
                body = r.read(limit + 1)
                expected = "application/pdf" if kind == "pdf" else "text/html"
                valid = (r.status == 200 and len(body) <= limit and r.headers.get_content_type() == expected
                         and (kind != "pdf" or body.startswith(b"%PDF-")))
                receipt = dict(url=url, source=source, format=kind, size=len(body), sha256=put(root, body),
                               retrieved=now(), status=r.status, charset=r.headers.get_content_charset() or "utf-8",
                               headers={k: r.headers[k] for k in ("Date", "Content-Type", "ETag", "Last-Modified")
                                        if k in r.headers})
                receipt["acquisition"] = record_attempt(root, receipt, attempt, "accepted" if valid else "held")
                if not valid:
                    raise ValueError("Unexpected or oversized county response. Acquisition receipt retained.")
                return receipt
        except HTTPError as error:
            try:
                body = error.read(65537)
            finally:
                error.close()
            record_attempt(root, dict(url=url, retrieved=now(), status=error.code, size=len(body),
                                      sha256=put(root, body), truncated=len(body) > 65536), attempt, "http_error")
            delay = error.headers.get("Retry-After", "")
            if (error.code not in (429, 500, 502, 503, 504) or attempt == 2
                    or (delay and (not delay.isdigit() or int(delay) > 30))):
                raise
            time.sleep(max(2**attempt, int(delay or 0)))
        except (URLError, TimeoutError):
            record_attempt(root, dict(url=url, retrieved=now(), status=None), attempt, "transport_error")
            if attempt == 2:
                raise
            time.sleep(2**attempt)


def record_attempt(root, receipt, attempt, outcome):
    raw = encode(dict(receipt=receipt, attempt=attempt+1, outcome=outcome))
    key = digest(raw)[:16]
    atomic(root/"acquisitions"/(key+".json"), raw)
    return key


def verify_attempt(root, key):
    raw = (root/"acquisitions"/(check_id(key)+".json")).read_bytes()
    if digest(raw)[:16] != key:
        raise ValueError("Acquisition receipt integrity failure")
    receipt = json.loads(raw)["receipt"]
    source_for(receipt["url"])
    if "sha256" in receipt and len(get(root, receipt["sha256"])) != receipt["size"]:
        raise ValueError("Acquisition response size changed")


def original(root, receipt):
    source_for(receipt["url"])
    raw = get(root, receipt["sha256"])
    if len(raw) != receipt["size"]:
        raise ValueError("County response size mismatch")
    if receipt.get("acquisition"):
        verify_attempt(root, receipt["acquisition"])
    return raw


class IndexPage(Page):
    def __init__(self):
        super().__init__()
        self.blocks, self.block, self.depth = [], None, 0

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag == "div" and "views-row" in d.get("class", "").split():
            self.block, self.depth = [], 1
        elif self.block is not None and tag == "div":
            self.depth += 1
        super().handle_starttag(tag, attrs)

    def handle_data(self, data):
        if self.block is not None:
            self.block.append(data)
        super().handle_data(data)

    def handle_endtag(self, tag):
        if self.block is not None and tag == "div":
            self.depth -= 1
            if not self.depth:
                self.blocks.append(clean(" ".join(self.block)))
                self.block = None
        super().handle_endtag(tag)


def html(root, receipt, parser=Page):
    p = parser()
    p.feed(original(root, receipt).decode(receipt.get("charset", "utf-8")))
    p.close()
    return p


def index_items(root, receipt):
    source, kind = source_for(receipt["url"])
    if kind != "index":
        raise ValueError("Expected a county audit index")
    p = html(root, receipt, IndexPage)
    found = {}
    for href, title in p.links:
        url = urljoin(receipt["url"], href)
        try:
            src, fmt = source_for(url)
        except ValueError:
            continue
        if src != source or fmt not in ("report", "pdf") or not title:
            continue
        if source == "osc":
            block = next((b for b in p.blocks if title in b), "")
            classes = block.split("|")[0].strip() if "|" in block else None
            if not classes or "County" not in classes.split(", "):
                raise ValueError("County class missing from a returned report")
        else:
            classes = "County-issued report"
        found[url] = dict(url=url, title=title, classes=classes, index_source=receipt["sha256"],
                          source=source, **SOURCES[source])
    if not found:
        raise ValueError("No supported audit links. Source layout may have changed.")
    # A next-page marker indicates more source material, never complete archive coverage.
    raw = original(root, receipt).decode(receipt.get("charset", "utf-8"))
    next_page = bool(re.search(r'<a[^>]*\brel="next"', raw))
    return sorted(found.values(), key=lambda i: i["url"], reverse=True), next_page


def index(root, source="osc", pages=1):
    if source not in SOURCES or not 1 <= pages <= (1 if source == "erie" else 8):
        raise ValueError("Use 1–8 OSC pages or one Erie index")
    receipts, seen = {}, set()
    for n in range(pages):
        if n:
            time.sleep(1)
        receipt = fetch(root, index_url(source, n))
        rows, more = index_items(root, receipt)
        urls = {i["url"] for i in rows}
        if seen & urls:
            raise ValueError("Repeated index results, possibly an ignored page or source revision")
        receipts[str(n)] = receipt
        seen |= urls
        if not more:
            break
    return save_capture(root, "county", receipts, mode="index", revision=REVISION, source=source,
                        requested_pages=pages)


def validate(root, cid):
    path, m = load_capture(root, "county", cid)
    if m["options"]["revision"] != REVISION:
        raise ValueError("Unknown county adapter revision")
    return path, m


def entries(root, m):
    items, seen, more = [], set(), False
    for n in range(len(m["sources"])):
        receipt = m["sources"][str(n)]
        source, kind = source_for(receipt["url"])
        if source != m["options"]["source"] or kind != "index":
            raise ValueError("Index source changed")
        rows, more = index_items(root, receipt)
        for row in rows:
            if row["url"] in seen:
                raise ValueError("Repeated county report")
            seen.add(row["url"])
            items.append(row)
    return items, more


def report_item(root, receipt, entry):
    source, fmt = source_for(receipt["url"])
    if receipt["url"] != entry["url"] or source != entry["source"]:
        raise ValueError("County report and index entry disagree")
    item = dict(entry, source_sha=receipt["sha256"], format=fmt, published=None)
    if fmt == "pdf":
        original(root, receipt)
        return dict(item, pdfs=[receipt["url"]], body="")
    p = html(root, receipt)
    title = clean(p.meta.get("og:title"))
    issued = clean("".join(p.fields.get("field--name-field-issued-date", []))).removeprefix("Issued Date").strip()
    body = "".join(p.scopes).strip()
    if not title or p.meta.get("og:url") != receipt["url"] or len(body) < 100 or not issued:
        raise ValueError("County report metadata or body unavailable")
    pdfs = []
    for href, _ in p.links:
        url = urljoin(receipt["url"], href)
        try:
            src, form = source_for(url)
        except ValueError:
            continue
        if src == source and form == "pdf" and url not in pdfs:
            pdfs.append(url)
    if not pdfs:
        raise ValueError("No full report PDF found")
    return dict(item, title=title, published=us_date(issued), pdfs=pdfs, body=body)


def capture(root, index_id, urls):
    _, m = validate(root, index_id)
    if m["options"]["mode"] != "index":
        raise ValueError("A county index capture is required")
    lookup = {i["url"]: i for i in entries(root, m)[0]}
    if not 1 <= len(urls) <= 12 or len(set(urls)) != len(urls) or not set(urls) <= set(lookup):
        raise ValueError("Select 1–12 distinct report URLs from the captured index")
    receipts = {}
    for n, url in enumerate(urls):
        if n:
            time.sleep(1)
        receipt = fetch(root, url)
        report_item(root, receipt, lookup[url])
        receipts[str(n)] = receipt
    return save_capture(root, "county", receipts, mode="reports", revision=REVISION, index=index_id)


def documents(root, library):
    _, reports = replay(root, library)
    if reports["mode"] != "reports":
        raise ValueError("A county report library is required")
    urls = {url for i in reports["items"] for url in i["pdfs"]}
    if not 1 <= len(urls) <= 24:
        raise ValueError("Choose a library with 1–24 full report PDFs")
    _, parent = validate(root, library)
    existing = {r["url"]: r for r in parent["sources"].values() if source_for(r["url"])[1] == "pdf"}
    version = subprocess.run(["pdftotext", "-v"], capture_output=True, check=True, timeout=10).stderr.decode().strip()
    receipts = {}
    for n, url in enumerate(sorted(urls)):
        if n and url not in existing:
            time.sleep(1)
        receipt = existing[url] if url in existing else fetch(root, url)
        with tempfile.TemporaryDirectory(dir=root) as folder:
            pdf, text = Path(folder)/"original.pdf", Path(folder)/"extracted.txt"
            pdf.write_bytes(original(root, receipt))
            subprocess.run(["pdftotext", "-layout", str(pdf), str(text)], check=True, timeout=60,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if not 0 < text.stat().st_size <= 15_000_000:
                raise ValueError("Empty or oversized county PDF extraction")
            raw = text.read_bytes()
        receipts[str(n)] = dict(receipt, extracted=put(root, raw), extracted_size=len(raw),
                                extractor=version, extraction_args=["-layout"])
    return save_capture(root, "county", receipts, mode="documents", revision=REVISION, library=library)


def replay(root, cid):
    path, m = validate(root, cid)
    options, mode = m["options"], m["options"]["mode"]
    extra = {}
    if mode == "index":
        items, more = entries(root, m)
        extra = dict(more_available=more, complete_archive=False)
    elif mode == "reports":
        _, parent = validate(root, options["index"])
        lookup = {i["url"]: i for i in entries(root, parent)[0]}
        items = [report_item(root, r, lookup[r["url"]]) for r in m["sources"].values()]
    elif mode == "documents":
        _, parent = replay(root, options["library"])
        expected = {url for i in parent["items"] for url in i["pdfs"]}
        if expected != {r["url"] for r in m["sources"].values()}:
            raise ValueError("County attachments do not match the report library")
        items = []
        for receipt in m["sources"].values():
            original(root, receipt)
            raw = get(root, receipt["extracted"])
            if len(raw) != receipt["extracted_size"]:
                raise ValueError("County extraction size mismatch")
            entries_ = [i for i in parent["items"] if receipt["url"] in i["pdfs"]]
            family = entries_[0]
            for n, text in enumerate(raw.decode("utf-8").split("\f"), 1):
                if clean(text):
                    items.append(dict(url=receipt["url"], title=family["title"], source=family["source"],
                                      publisher=family["publisher"], publisher_id=family["publisher_id"],
                                      classes=family["classes"], published=family["published"],
                                      family=family["url"], source_sha=receipt["sha256"], extracted=receipt["extracted"],
                                      page=n, body=text))
    elif mode == "crossref":
        _, docs = replay(root, options["documents"])
        if docs["mode"] != "documents":
            raise ValueError("Cross-reference requires retained county page text")
        items = []
        for capture in options["histories"]:
            _, h = state_checks.replay(root, capture, allow_build=False)
            if h["mode"] == "ogs":
                raise ValueError("Choose saved contract histories")
            for contract in h["items"]:
                fields = contract["detail"].get("fields", {})
                terms = {contract["contract"]["payee"], fields.get("Vendor Name", ""),
                         fields.get("Contract Number", ""), contract["contract"]["contract"]}
                hits = []
                for i, doc in enumerate(docs["items"]):
                    for term in sorted(terms - {""}):
                        found = snippets(doc["body"], term)
                        if found:
                            hits.append(dict(term=term, snippets=found, item=i, page=doc["page"],
                                             source_sha=doc["source_sha"], publisher_id=doc["publisher_id"],
                                             url=doc["url"], family=doc["family"]))
                items.append(dict(history=capture, contract=contract["contract"]["contract"],
                                  payee=contract["contract"]["payee"], short_number=fields.get("Contract Number"),
                                  history_status=contract["status"], pages_searched=len(docs["items"]), mentions=hits))
    else:
        raise ValueError("Unsupported county capture mode")
    return path, dict(capture=path.name, created=m["created"], **options, **extra, items=items)


def crossref(root, documents, histories):
    if replay(root, documents)[1]["mode"] != "documents":
        raise ValueError("Choose a county document capture")
    if not 1 <= len(histories) <= 12 or len(histories) != len(set(histories)):
        raise ValueError("Choose 1–12 distinct saved contract histories")
    for capture in histories:
        if state_checks.replay(root, capture, allow_build=False)[1]["mode"] == "ogs":
            raise ValueError("Choose histories, not a payment comparison")
    return save_capture(root, "county", {}, mode="crossref", revision=REVISION,
                        documents=documents, histories=histories)


def verify(root, cid):
    path, data = replay(root, cid)
    results = path/"results.json"
    if results.exists() and results.read_bytes() != encode(data):
        raise ValueError("County results disagree with replay")
    return data
