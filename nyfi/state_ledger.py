"""New York State agency payments. Keep the original ZIP and index contract-bearing rows."""
from collections import Counter
from datetime import date
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile
from urllib.parse import urlencode
from urllib.request import Request, build_opener
from zipfile import BadZipFile, ZipFile

from . import VERSION
from .sources import NoRedirect
from .store import atomic, check_id, load_capture, now, put, save_capture

BASE = "https://wwe2.osc.state.ny.us/transparency/"
EXPORT = BASE + "checkbook/exportData.cfm"
DETAIL = BASE + "contracts/contracttransactions.cfm?Contract="
MAX_ARCHIVE = 275_000_000
HEADER = ("Vendor ID", "Payee/Vendor", "Payment Date", "Agency/Business Unit",
          "Document ID", "Amount", "Purpose", "Contract ID")
DIRECT = re.compile(r"[0-9]{25}")


def file_hash(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fiscal_name(year):
    return f"Fiscal Year {year} - {year + 1}.txt"


def fetch(url, form=None):
    data = urlencode(form).encode() if form else None
    req = Request(url, data=data, headers={"User-Agent": f"NYFI/{VERSION} public records research"})
    limit = MAX_ARCHIVE if form else 3_000_000
    with build_opener(NoRedirect).open(req, timeout=120) as resp:
        body = resp.read(limit + 1)
        if len(body) > limit or resp.status != 200:
            raise ValueError("State response exceeds bounds or failed")
        meta = dict(url=url, method="POST" if form else "GET", form=form, status=resp.status,
                    size=len(body), retrieved=now(),
                    headers={k: resp.headers[k] for k in ("Date", "Content-Type", "ETag", "Last-Modified")
                             if k in resp.headers})
        return body, meta


def archive_path(root, meta):
    path = root / "objects" / check_id(meta["sha256"], 64)
    if path.stat().st_size != meta["size"] or file_hash(path) != meta["sha256"]:
        raise ValueError("Payment archive integrity failure")
    return path


def acquire(root, year, archive=None, receipt=None):
    if not 2012 <= year <= date.today().year:
        raise ValueError("Use the starting year of a published NY fiscal year")
    form = {"radPageChoice": "entireDB", "selFiscalYear": fiscal_name(year) + ".zip"}
    if archive is None:
        if receipt:
            raise ValueError("A receipt requires an archive")
        body, meta = fetch(EXPORT, form)
    else:
        if not archive.is_file() or archive.stat().st_size > MAX_ARCHIVE:
            raise ValueError("Provide a regular state fiscal-year ZIP up to 275 MB")
        body = archive.read_bytes()
        meta = dict(url=EXPORT, method="local import", retrieved=now(), size=len(body))
        if receipt:
            meta = json.loads(receipt.read_bytes())
            if (meta["url"] != EXPORT or meta["size"] != len(body)
                    or meta["sha256"] != hashlib.sha256(body).hexdigest()
                    or meta["form"].get("selFiscalYear") != form["selFiscalYear"]
                    or meta["form"].get("radPageChoice") != "entireDB"):
                raise ValueError("Archive and receipt do not agree")
    if not body.startswith(b"PK\x03\x04"):
        raise ValueError("Expected a ZIP archive. The publisher may have returned an error page.")
    meta["sha256"] = put(root, body)
    del body
    # Validate and count every row before publishing a usable capture.
    with tempfile.TemporaryDirectory(dir=root) as folder:
        db = Path(folder) / "index.sqlite3"
        stats = build(db, root / "objects" / meta["sha256"], year)
        cid = save_capture(root, "ledgers", {"archive": meta}, year=year, stats=stats)
        install(db, root / "ledgers" / cid)
    return cid


@lru_cache(maxsize=5000)
def iso_date(text):
    if not re.fullmatch(r"\d{2}/\d{2}/\d{4}", text):
        raise ValueError("Invalid calendar date")
    return date(int(text[6:]), int(text[:2]), int(text[3:5])).isoformat()


def amount(text):
    if not re.fullmatch(r"-?(?:[0-9]+(?:\.[0-9]{1,2})?|\.[0-9]{1,2})", text):
        return None
    whole, _, fraction = text.lstrip("-").partition(".")
    return (-1 if text.startswith("-") else 1) * (int(whole or 0) * 100 + int(fraction.ljust(2, "0")))


def classify(cid):
    if not cid:
        return "no_id"
    if DIRECT.fullmatch(cid):
        return "direct"
    if "," in cid:
        return "mixed" if "non contract" in cid.casefold() else "multiple"
    if re.fullmatch(r"[A-Z0-9]{5,6}-[A-Z0-9]+- *[0-9]+", cid):
        return "composite"
    return "other"


def record_fields(raw, line):
    if len(raw) > 65536:
        raise ValueError(f"Oversized payment row at line {line}")
    # A quoted label may contain a literal tab. Split on full field boundaries.
    record = raw.rstrip(b"\r\n").removesuffix(b"\t")
    parts = record[1:-1].split(b'"\t"')
    if len(parts) != 8 or not record.startswith(b'"') or not record.endswith(b'"'):
        raise ValueError(f"Malformed state payment row at line {line}")
    return parts


def stream(archive, year, stats):
    counts = Counter()
    start, end = f"{year}-04-01", f"{year+1}-04-01"
    with ZipFile(archive) as z:
        members = z.infolist()
        if len(members) != 1 or members[0].filename != fiscal_name(year) or members[0].file_size > 1_500_000_000:
            raise ValueError("Expected one bounded fiscal-year text member")
        with z.open(members[0]) as f:
            header = [f.readline(4096).decode("utf-8-sig").strip() for _ in range(7)]
            if (header[0] != "Report Parameters" or not header[1].startswith("Number of records: ")
                    or header[3] != "Payments made during: " + fiscal_name(year)[:-4]
                    or header[6].split("\t") != [f'"{name}"' for name in HEADER]):
                raise ValueError("State ledger schema or fiscal year changed")
            expected = int(header[1].split(":")[1].strip().replace(",", ""))
            stats.update(member=members[0].filename, rows=expected, published=header[2], updated=header[4])
            for line, raw in enumerate(iter(lambda: f.readline(65537), b""), 8):
                parts = record_fields(raw, line)
                cid = parts[7].decode("utf-8").strip()
                kind = classify(cid)
                counts[kind] += 1
                if kind == "no_id":
                    continue
                vendor, payee, paid, agency, voucher, value, purpose = [
                    x.decode("utf-8").replace('""', '"').strip() for x in parts[:7]]
                paid = iso_date(paid)
                if not start <= paid < end:
                    raise ValueError(f"Payment outside file year at line {line}")
                yield (line, cid, kind, paid, agency, vendor, payee, voucher, amount(value), purpose)
    if counts.total() != expected or expected < 1:
        raise ValueError("Archive record count disagrees with header or is empty")
    stats["kinds"] = dict(counts)


def build(db, archive, year):
    conn = sqlite3.connect(db)
    stats = {}
    try:
        conn.executescript("""
            PRAGMA temp_store=FILE;
            PRAGMA synchronous=OFF;
            PRAGMA journal_mode=OFF;
            CREATE TABLE payments(line INTEGER PRIMARY KEY, contract TEXT, kind TEXT, paid TEXT,
                agency TEXT, vendor_id TEXT, payee TEXT, voucher TEXT, cents INTEGER, purpose TEXT);
        """)
        conn.executemany("INSERT INTO payments VALUES (?,?,?,?,?,?,?,?,?,?)", stream(archive, year, stats))
        conn.executescript("""
            CREATE INDEX by_contract ON payments(contract, paid);
            CREATE INDEX by_voucher ON payments(agency COLLATE NOCASE, voucher);
            CREATE TABLE contracts AS
            SELECT contract, min(agency) AS agency, min(payee) AS payee,
                count(*) AS rows, count(DISTINCT agency) AS agencies,
                count(DISTINCT vendor_id) AS vendors, count(DISTINCT payee) AS labels,
                count(DISTINCT voucher) AS documents, min(paid) AS first_day, max(paid) AS last_day,
                sum(cents) AS raw_cents, sum(cents<0) AS credits,
                sum(cents IS NULL OR voucher='' OR vendor_id='' OR agency='' OR payee='') AS incomplete
            FROM payments WHERE kind='direct' GROUP BY contract;
            CREATE UNIQUE INDEX lookup ON contracts(contract);
            CREATE TABLE repeats AS
            SELECT contract, agency, vendor_id, payee, paid, cents, count(*) AS rows,
                   count(DISTINCT voucher) AS documents
            FROM payments WHERE kind='direct' AND cents>0 AND voucher<>'' AND vendor_id<>''
            GROUP BY contract, agency, vendor_id, payee, paid, cents
            HAVING count(DISTINCT voucher)>1;
            CREATE INDEX repeat_key ON repeats(contract);
        """)
        for label, query in {
            "direct_ids": "SELECT count(*) FROM contracts",
            "paying_units": "SELECT count(DISTINCT agency) FROM payments WHERE kind='direct' AND agency<>''",
            "multi_agency_ids": "SELECT count(*) FROM contracts WHERE agencies>1",
            "multi_vendor_ids": "SELECT count(*) FROM contracts WHERE vendors>1",
            "repeat_groups": "SELECT count(*) FROM repeats",
            "repeat_ids": "SELECT count(DISTINCT contract) FROM repeats",
            "unreadable_amounts": "SELECT count(*) FROM payments WHERE cents IS NULL",
        }.items():
            stats[label] = conn.execute(query).fetchone()[0]
    except BadZipFile as exc:
        raise ValueError("Invalid or damaged state archive") from exc
    finally:
        conn.close()
    return stats


def install(db, path):
    db.replace(path / "index.sqlite3")
    atomic(path / "index.sha256", file_hash(path / "index.sqlite3").encode(), replace=True)


def connect(root, ledger, rebuild=False, *, allow_build=True):
    path, manifest = load_capture(root, "ledgers", ledger)
    archive = archive_path(root, manifest["sources"]["archive"])
    db = path / "index.sqlite3"
    checksum = path / "index.sha256"
    if rebuild or not db.exists() or not checksum.exists():
        if not allow_build:
            raise ValueError("An existing payment index is required")
        with tempfile.TemporaryDirectory(dir=path) as folder:
            tmp = Path(folder) / "index.sqlite3"
            stats = build(tmp, archive, manifest["options"]["year"])
            if stats != manifest["options"]["stats"]:
                raise ValueError("Ledger statistics changed during replay")
            install(tmp, path)
    if checksum.read_text() != file_hash(db):
        raise ValueError("Derived ledger index changed. Rebuild with state-index.")
    conn = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TEMP VIEW linked AS
        SELECT p.*, CASE
            WHEN cents IS NULL OR agency='' OR vendor_id='' OR payee='' OR voucher='' THEN 'incomplete'
            WHEN EXISTS (SELECT 1 FROM payments other WHERE other.agency=p.agency COLLATE NOCASE
                         AND other.voucher=p.voucher AND other.line<>p.line) THEN 'shared_document'
            END AS hold
        FROM payments p WHERE kind='direct'
    """)
    return path, manifest, conn


def find(conn, query="", repeated=False, contract=None, limit=50, offset=0):
    """Page either contract summaries or exact-ID payments. No wildcard interpretation."""
    if contract:
        if query or repeated or not DIRECT.fullmatch(contract):
            raise ValueError("Use a single 25-digit contract ID without other search filters")
        sql = "SELECT * FROM linked WHERE contract=? ORDER BY paid,line"
        values = (contract,)
    else:
        sql = """SELECT c.*, (SELECT count(*) FROM repeats r WHERE r.contract=c.contract) AS groups_found
                 FROM contracts c WHERE 1"""
        values = ()
        if repeated:
            sql += " AND groups_found>0"
        if query:
            sql += """ AND c.contract IN (SELECT contract FROM payments WHERE kind='direct'
                       AND (instr(lower(agency),lower(?)) OR instr(lower(payee),lower(?))
                            OR instr(lower(voucher),lower(?))))"""
            values = (query,) * 3
        sql += " ORDER BY c.contract"
    rows = list(conn.execute(sql + " LIMIT ? OFFSET ?", (*values, limit + 1, offset)))
    return dict(contract=contract, offset=offset, more=len(rows) > limit,
                items=[dict(row) for row in rows[:limit]])
