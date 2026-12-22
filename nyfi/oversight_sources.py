"""Bounded captures of public oversight records. All parsers operate on retained bytes."""
from datetime import datetime
from html.parser import HTMLParser
from http.cookiejar import CookieJar
import re
import time
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener

from . import VERSION
from .rules import clean
from .sources import NoRedirect
from .store import get, now, put, save_capture

OGS = "https://ogs.ny.gov/debarred-and-non-responsible-entities"
DOL = "https://apps.labor.ny.gov/EDList/searchResults.do"
AUDIT_INDEXES = (
    "https://www.osc.ny.gov/state-agencies/audits/new-releases",
    "https://www.osc.ny.gov/state-agencies/audits/by-agency",
)
PAGE_SIZE = 50


def audit_url(url):
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and parsed.netloc == "www.osc.ny.gov"
            and not parsed.query and not parsed.fragment
            and re.fullmatch(r"/state-agencies/audits/\d{4}/\d{2}/\d{2}/[a-z0-9-]+", parsed.path))


def audit_pdf(url):
    p = urlsplit(url)
    return (p.scheme == "https" and p.netloc == "www.osc.ny.gov" and not p.query and not p.fragment
            and re.fullmatch(r"/files/state-agencies/audits/(?:[0-9]{4}/)?pdf/[A-Za-z0-9_-]+\.pdf", p.path))


def allowed(url):
    if url in (OGS, DOL, *AUDIT_INDEXES) or audit_url(url) or audit_pdf(url):
        return True
    p = urlsplit(url)
    q = parse_qs(p.query, keep_blank_values=True)
    expected = {k: [v] for k, v in dol_form().items()}
    pages = [k for k in q if re.fullmatch(r"d-\d+-p", k)]
    return (p.scheme == "https" and p.netloc == "apps.labor.ny.gov"
            and p.path == "/EDList/Pages/resultsPage.jsp" and not p.fragment
            and len(pages) == 1 and len(q[pages[0]]) == 1 and q[pages[0]][0].isdigit()
            and 1 <= int(q[pages[0]][0]) <= 40
            and set(q) == set(expected) | set(pages)
            and all(q[k] == v for k, v in expected.items()))


def fetch(root, url, form=None, *, opener=None):
    if not allowed(url):
        raise ValueError("Unsupported oversight URL")
    request = Request(url, data=urlencode(form).encode() if form is not None else None,
                      headers={"User-Agent": f"NYFI/{VERSION} public records research"})
    with (opener or build_opener(NoRedirect)).open(request, timeout=60) as response:
        limit = 12_000_000 if audit_pdf(url) else 3_000_000
        body = response.read(limit + 1)
        expected = "application/pdf" if audit_pdf(url) else "text/html"
        if (response.status != 200 or len(body) > limit
                or response.headers.get_content_type() != expected
                or (audit_pdf(url) and not body.startswith(b"%PDF-"))):
            raise ValueError("Expected a bounded oversight HTML response")
        return dict(url=url, form=form, method="POST" if form is not None else "GET",
                    retrieved=now(),
                    status=response.status, size=len(body), sha256=put(root, body),
                    charset=response.headers.get_content_charset() or "utf-8",
                    headers={k: response.headers[k] for k in ("Date", "Content-Type", "ETag", "Last-Modified")
                             if k in response.headers})


class Page(HTMLParser):
    """Collect visible text, scoped tables, and anchors without executing the document."""
    def __init__(self):
        super().__init__()
        self.tables, self.links, self.text, self.scopes, self.headings = [], [], [], [], []
        self.table = self.row = self.cell = self.anchor = self.heading = None
        self.stack = []
        self.parents = []
        self.skip = 0
        self.meta, self.fields = {}, {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and attrs.get("property") in ("og:title", "og:url"):
            self.meta[attrs["property"]] = attrs.get("content", "")
        if tag in ("script", "style"):
            self.skip += 1
        if self.skip:
            return
        if tag not in ("br", "hr", "img", "input", "meta", "link", "source", "wbr", "area", "embed"):
            self.stack.append((tag, attrs))
        if tag == "table":
            self.parents.append((self.table, self.row, self.cell))
            self.table, self.row, self.cell = [], None, None
        if tag == "tr" and self.table is not None:
            self.row = []
        if tag in ("td", "th") and self.row is not None:
            self.cell = []
        if tag == "a":
            self.anchor = [attrs.get("href", ""), []]
        if tag in ("h1", "h2", "h3"):
            self.heading = [tag, []]
        if tag in ("br", "p", "li", "div", "tr", "h1", "h2", "h3"):
            self.add("\n")

    def add(self, data):
        if self.skip:
            return
        self.text.append(data)
        if self.cell is not None:
            self.cell.append(data)
        if self.anchor is not None:
            self.anchor[1].append(data)
        if self.heading is not None:
            self.heading[1].append(data)
        classes = " ".join(a.get("class", "") for t, a in self.stack)
        if "field--name-body" in classes and any(t == "article" for t, a in self.stack):
            self.scopes.append(data)
        for field in ("field--name-field-issued-date", "field--name-field-ctsga-agency-authority"):
            if field in classes:
                self.fields.setdefault(field, []).append(data)

    def handle_data(self, data):
        self.add(data)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag in ("td", "th") and self.cell is not None:
            self.row.append("".join(self.cell).strip())
            self.cell = None
        if tag == "tr":
            if self.row and self.table is not None:
                self.table.append(self.row)
            self.row = None
        if tag == "table" and self.table is not None:
            self.tables.append(self.table)
            self.table, self.row, self.cell = self.parents.pop()
        if tag == "a" and self.anchor is not None:
            self.links.append((self.anchor[0], clean("".join(self.anchor[1]))))
            self.anchor = None
        if tag in ("h1", "h2", "h3") and self.heading is not None:
            self.headings.append((self.heading[0], clean("".join(self.heading[1]))))
            self.heading = None
        for i in range(len(self.stack)-1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        if tag in ("table", "tr", "td", "th", "p", "div", "li", "h1", "h2", "h3"):
            self.text.append("\n")


def page(root, receipt):
    if not allowed(receipt["url"]):
        raise ValueError("Unrecognized oversight receipt URL")
    body = get(root, receipt["sha256"])
    if len(body) != receipt["size"]:
        raise ValueError("Oversight response size changed")
    parser = Page()
    parser.feed(body.decode(receipt.get("charset") or ("cp1252" if "labor.ny.gov" in receipt["url"] else "utf-8")))
    parser.close()
    return parser


def us_date(value):
    value = clean(value)
    for fmt in ("%m/%d/%Y", "%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError("Unrecognized oversight date")


def parse_ogs(p, sha):
    expected = ["Contractor Name & Address", "FEIN #", "Agency/Authority Name",
                "Agency/Authority Contact Email & Phone Number", "Date of Non-Responsibility Determination"]
    tables = [t for t in p.tables if t and list(map(clean, t[0])) == expected]
    if len(tables) != 1 or len(tables[0]) < 2:
        raise ValueError("OGS responsibility table unavailable or changed")
    items = []
    for n, row in enumerate(tables[0][1:], 1):
        if len(row) != 5 or not clean(row[0]) or not clean(row[2]):
            raise ValueError("OGS responsibility row changed")
        # Only the first line is a primary name. Later lines can contain aliases and addresses.
        name = next((clean(s) for s in row[0].splitlines() if clean(s)), "")
        items.append(dict(name=name, alias="", agency=clean(row[2]), start=us_date(row[4]), end=None,
                          kind="non_responsibility", source=sha, row=n))
    return items


def dol_form(agency="dolSearch", query=""):
    if agency not in ("dolSearch", "wcbSearch") or len(query) > 120:
        raise ValueError("Choose DOL or WCB and a bounded employer search")
    if agency == "wcbSearch" and not clean(query):
        raise ValueError("WCB requires an employer search")
    return dict(searchRadioBox=agency, dolDisplay="inline" if agency == "dolSearch" else "none",
                wcbDisplay="inline" if agency == "wcbSearch" else "none", article="both",
                tin="", employerName=query, employerDBAName="", city="", state="", zip="",
                debarrmentStartDate="", debarrmentEndDate="", agencyKey="")


def parse_dol(p, sha, agency):
    expected = ["Agency", "Fiscal Officer", "FEIN", "Employer Name", "Employer DBA Name", "Address",
                "Debarment Start Date", "Debarment End Date"]
    tables = [t for t in p.tables if t and list(map(clean, t[0])) == expected]
    text = clean("".join(p.text))
    banners = re.findall(r"([0-9,]+) items? found, displaying ([0-9,]+) to ([0-9,]+)", text)
    if not tables:
        if ("NYSDOL Debarments" in text and "At least one search criteria" not in text
                and re.search(r"(?:No (?:items|records)(?: were)? found|No results found|Nothing found to display\.)", text, re.I)):
            return [], 0, 0, 0, None
        raise ValueError("Debarment result table or explicit empty result unavailable")
    if len(tables) != 1 or not banners or len(set(banners)) != 1:
        raise ValueError("Debarment paging markers changed")
    total, start, end = map(lambda s: int(s.replace(",", "")), banners[0])
    rows = tables[0][1:]
    if len(rows) != end-start+1 or len(rows) > PAGE_SIZE or not 1 <= start <= end <= total <= 2000:
        raise ValueError("Incomplete or oversized debarment result")
    items = []
    for n, row in enumerate(rows, start):
        if len(row) != 8 or clean(row[0]) != agency or not clean(row[3]):
            raise ValueError("Debarment row schema or agency changed")
        a, b = us_date(row[6]), us_date(row[7])
        if a > b:
            raise ValueError("Reversed debarment period")
        items.append(dict(name=clean(row[3]), alias=clean(row[4]), agency=clean(row[1]),
                          start=a, end=b, kind="public_work_debarment", source=sha, row=n))
    next_links = [urljoin(DOL, href) for href, label in p.links if label.casefold() == "next"]
    if len(next_links) > 2 or (end < total and not next_links) or len(set(next_links)) > 1:
        raise ValueError("Unclear debarment next page")
    return items, total, start, end, next_links[0] if next_links else None


def registry(root):
    opener = build_opener(NoRedirect, HTTPCookieProcessor(CookieJar()))
    records = {"ogs": fetch(root, OGS)}
    # Only the DOL query permits an unfiltered snapshot. WCB is a separate targeted search.
    form = dol_form()
    receipt = fetch(root, DOL, form, opener=opener)
    start, total, index = 1, None, 0
    while True:
        items, count, first, last, next_url = parse_dol(page(root, receipt), receipt["sha256"], "DOL")
        if first != start or (total is not None and total != count):
            raise ValueError("DOL results changed during capture")
        records["dol_" + str(index)] = receipt
        if last == count:
            break
        if not next_url or not allowed(next_url) or index >= 39:
            raise ValueError("DOL snapshot capped")
        start, total, index = last+1, count, index+1
        time.sleep(1)
        receipt = fetch(root, next_url, opener=opener)
    parse_ogs(page(root, records["ogs"]), records["ogs"]["sha256"])
    return save_capture(root, "oversight", records, mode="registry", revision=1)


def registry_rows(root, m):
    receipts = m["sources"]
    if receipts["ogs"]["url"] != OGS:
        raise ValueError("Wrong OGS snapshot URL")
    rows = parse_ogs(page(root, receipts["ogs"]), receipts["ogs"]["sha256"])
    total, start, last = None, 1, 0
    names = [n for n in receipts if n.startswith("dol_")]
    if set(names) != {"dol_"+str(n) for n in range(len(names))}:
        raise ValueError("Missing DOL page")
    for n in range(len(names)):
        receipt = receipts["dol_"+str(n)]
        if n == 0:
            if receipt["url"] != DOL or receipt.get("form") != dol_form():
                raise ValueError("Wrong DOL initial query")
        elif receipt["url"] != next_url or receipt.get("form") is not None:
            raise ValueError("Wrong DOL next page")
        items, count, first, last, next_url = parse_dol(page(root, receipt), receipt["sha256"], "DOL")
        if first != start or (total is not None and count != total):
            raise ValueError("DOL page count or order changed")
        rows += items
        total, start = count, last+1
    if not names or last != total:
        raise ValueError("Incomplete DOL snapshot")
    return rows
