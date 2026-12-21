"""Only these public endpoints can provide records. Catalog hits cannot add URLs."""
import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import VERSION
from .store import get, now, put, save_capture

NYS = "data.ny.gov"
NYC = "data.cityofnewyork.us"
COMMON = (
    "authority_name fiscal_year_end_date vendor_name procurement_description "
    "award_process award_date end_date contract_amount amount_expended_for_fiscal_year "
    "fair_market_value fmv_explanation"
)
SOURCES = {
    "state": (NYS, "ehig-g5x3", "Procurement Report for State Authorities",
              COMMON + " transaction_number amount_expended_to_date number_of_bids_or_proposals_received"),
    "local": (NYS, "8w5p-k45m", "Procurement Report for Local Authorities", COMMON),
    "nyc": (NYC, "qyyg-4tf5", "Recent Contract Awards",
            "agency_name start_date vendor_name short_title selection_method_description "
            "request_id pin contract_amount type_of_notice_description"),
}
PAGE = 10000


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Unexpected redirect. Check the publisher URL.")


def fetch(root, url):
    request = Request(url, headers={"User-Agent": f"NYFI/{VERSION} (public data research)",
                                    "Accept": "application/json", "Accept-Encoding": "identity"})
    for attempt in range(3):
        try:
            with build_opener(NoRedirect).open(request, timeout=45) as response:
                body = response.read(32_000_001)
                if len(body) > 32_000_000:
                    raise ValueError("Response exceeds 32 MB. Reduce the sample.")
                if response.status != 200 or response.headers.get_content_type() != "application/json":
                    raise ValueError("Expected an HTTP 200 JSON response")
                parsed = json.loads(body)
                return parsed, dict(url=url, retrieved=now(), status=response.status,
                                    headers={k: response.headers[k] for k in
                                             ("Date", "Last-Modified", "ETag", "Content-Type")
                                             if k in response.headers},
                                    size=len(body), sha256=put(root, body))
        except HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
            delay = error.headers.get("Retry-After", "")
            if delay and (not delay.isdigit() or int(delay) > 30):
                raise
            time.sleep(max(2 ** attempt, int(delay or 0)))
        except (TimeoutError, URLError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def collect(root, source, limit, year):
    host, code, title, fields = SOURCES[source]
    date = "start_date" if source == "nyc" else "fiscal_year_end_date"
    args = {"$select": ":id as row_id," + fields.replace(" ", ","),
            "$order": f"{date} DESC, :id ASC"}
    if year:
        args["$where"] = f"{date} >= '{year}-01-01' AND {date} < '{year + 1}-01-01'"
    pages = []
    seen = set()
    while len(seen) <= limit:
        count = min(PAGE, limit + 1 - len(seen))
        params = urlencode(dict(args, **{"$limit": count, "$offset": len(seen)}))
        rows, receipt = fetch(root, f"https://{host}/resource/{code}.json?{params}")
        if not isinstance(rows, list) or len(rows) > count:
            raise ValueError(f"Unexpected page for {source}")
        for row in rows:
            if not row.get("row_id") or row["row_id"] in seen:
                raise ValueError("Missing or repeated row ID, possibly a change while paging. Retry.")
            seen.add(row["row_id"])
        pages.append(dict(receipt, count=len(rows)))
        if len(rows) < count or len(seen) > limit:
            break
        time.sleep(0.4)
    return dict(name=title, portal=f"https://{host}/d/{code}", pages=pages,
                used=min(len(seen), limit), truncated=len(seen) > limit)


def run(root, sources, limit, year):
    captures = {name: collect(root, name, limit, year) for name in sources}
    return save_capture(root, "runs", captures, year=year, limit=limit, synthetic=False)


def read_rows(root, manifest):
    result = []
    for source, meta in manifest["sources"].items():
        seen = set()
        for page in meta["pages"]:
            raw = get(root, page["sha256"])
            rows = json.loads(raw)
            if len(rows) != page["count"] or len(raw) != page["size"]:
                raise ValueError("Page counts do not match receipt")
            for offset, row in enumerate(rows):
                if row["row_id"] in seen:
                    raise ValueError("Duplicate source row ID")
                seen.add(row["row_id"])
                if len(seen) <= meta["used"]:
                    result.append(dict(source=source, page=page["sha256"],
                                       offset=offset, fields=row))
        if len(seen) != meta["used"] + int(meta["truncated"]):
            raise ValueError("Capture row count does not match receipt")
    return result
