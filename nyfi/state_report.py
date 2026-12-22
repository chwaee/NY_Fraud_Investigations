"""Script-free private reports with links to the exact machine-readable comparisons."""
from collections import Counter, defaultdict
from contextlib import closing
from html import escape
import os

from . import state_checks, state_ledger
from .rules import cents, money
from .store import atomic, encode, load_capture

STYLE = """
*{box-sizing:border-box}html{color-scheme:light;scroll-padding-top:20px}
body{background:#f3f6f5;color:#172e39;font:16px/1.6 system-ui,sans-serif;margin:0}
main{max-width:1230px;margin:auto;padding:clamp(16px,3vw,44px)}header{border-top:5px solid #117466;padding:20px 0}
small{letter-spacing:.09em;text-transform:uppercase;font-weight:700;color:#126459}
h1,h2{line-height:1.2;letter-spacing:-.03em}h1{font-size:clamp(28px,4vw,44px);margin:12px 0}
p{max-width:82ch;overflow-wrap:anywhere}a{color:#075e61;text-underline-offset:3px}b{font-variant-numeric:tabular-nums}
section,details{margin:16px 0;background:white;border:1px solid #d6e1de;border-radius:9px;padding:16px}
summary{font-weight:650;cursor:pointer;overflow-wrap:anywhere;padding:4px}details[open] summary{color:#086255}
.table-scroll{overflow:auto;border:1px solid #d6e1de;border-radius:6px;margin:12px 0}
table{border-collapse:collapse;width:100%;font-size:14px;text-align:left}
th,td{padding:10px;vertical-align:top;border-bottom:1px solid #dfe7e6;font-variant-numeric:tabular-nums}
td{max-width:340px;overflow-wrap:anywhere}th{white-space:nowrap;color:#45606a;background:#edf4f2}
code{overflow-wrap:anywhere}pre{white-space:pre-wrap;overflow-wrap:anywhere;padding:12px;background:#edf4f2;border-radius:6px}
tr:hover{background:#fff7dc}nav a{display:inline-block;margin:5px 18px 5px 0;padding:4px 0}
blockquote{margin:16px 0;padding:8px 18px;border-left:4px solid #117466;white-space:pre-wrap;overflow-wrap:anywhere}
:focus-visible{outline:3px solid #a34c00;outline-offset:4px}.skip{position:absolute;top:-80px;left:16px}
.skip:focus{top:12px;background:white;padding:12px;z-index:1}.lede{font-size:1.2rem}.meta{color:#45606a;font-size:.9rem}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:12px}
.metrics section{margin:0}.metrics strong{display:block;font-size:2rem;font-variant-numeric:tabular-nums}
.metrics span{font-size:.9rem;color:#45606a}.warning{border-left:5px solid #a34c00;background:#fff8eb}
footer{padding:20px 0;color:#45606a;font-size:.9rem}
@media(max-width:600px){section,details{padding:12px}th,td{padding:8px}h2{font-size:1.3rem}}
@media print{body{background:white;color:black;font-size:10pt}main{max-width:none;padding:0}
nav,.skip{display:none}section,details{border-color:#aaa;border-radius:0;break-inside:auto}
details>*:not(summary){display:block!important}details::details-content{content-visibility:visible!important}
thead{display:table-header-group}tr,blockquote{break-inside:avoid}.table-scroll{overflow:visible}
a{color:black}h1{font-size:24pt}pre{background:white;white-space:pre-wrap}.metrics{display:flex;gap:12px}}
"""
WHY = {
    "amount_unresolved": "No exact amount on that ID in this year. Remaining lines exclude one-to-one candidates. "
                         "A signed difference against a sole remaining line is only a comparison. Check adjustments.",
    "different_quarter": "Same ID and amount found outside the published quarter. Compare reporting cutoffs.",
    "possible_split": "Multiple positive lines on one day and document add to the amount. Inspect all allocations.",
    "no_direct_id": "No single matching contract ID in the indexed year. Check coverage.",
    "multiple_osc": "More than one OSC line has the same full ID, amount and quarter.",
    "multiple_ogs": "More than one OGS row could claim the same OSC line.",
    "label_difference": "Agency or vendor text differs. Check the vendor record and agency relationship.",
    "shorter_label": "The OSC payee text is a prefix of the longer OGS label. Possible truncation or "
                     "additional parties. A prefix alone cannot establish identity.",
    "document_review": "The state line has missing fields or a document repeated among contract-bearing lines.",
    "unsupported_key": "The comparison lacks a supported identifier, party, amount or period.",
    "one_to_one": "Unique in both directions by ID, cents and quarter. Unit and vendor labels agree. "
                  "OGS lacks a voucher key, so the payment identity remains provisional.",
}


def esc(value):
    return escape(str(value if value is not None else "—"))


def cash(value):
    return "—" if value is None else ("−" if value < 0 else "") + money(abs(value))


def words(code):
    return code.replace("_", " ").capitalize()


def table(headers, rows):
    head = "".join(f'<th scope="col">{esc(h)}</th>' for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in row) + "</tr>" for row in rows)
    if not body:
        body = f'<tr><td colspan="{len(headers)}">No recorded items.</td></tr>'
    label = esc("Data table with columns " + ", ".join(headers))
    return f'<div class="table-scroll" role="region" aria-label="{label}" tabindex="0"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def page(path, title, body, *, section="State agency records", workspace=None):
    home = ""
    if workspace is not None and (workspace/"index.html").is_file():
        href = os.path.relpath(workspace/"index.html", path.parent)
        home = f'<nav aria-label="Workspace"><a href="{esc(href)}">Research workbench</a></nav>'
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{esc(title)} · NYFI</title><style>{STYLE}</style></head><body><a class="skip" href="#main">Skip to content</a>
<main id="main">{home}<header>
<small>NYFI &nbsp; / &nbsp; {esc(section)} &nbsp; / &nbsp; Private</small>
<h1>{esc(title)}</h1>Review questions only. These records cannot establish fraud or verify delivery.</header>
{body}<footer>NYFI · Private local research · Keep source records, contrary evidence and human decisions together.</footer></main></body></html>"""
    atomic(path, html.encode(), replace=True)


def overview(root, lid, rebuild=False):
    path, m, conn = state_ledger.connect(root, lid, rebuild)
    stats = m["options"]["stats"]
    with closing(conn):
        held = list(conn.execute("SELECT hold,count(*) FROM linked GROUP BY hold"))
        units = conn.execute("SELECT count(DISTINCT lower(agency)) FROM payments WHERE kind='direct' AND agency<>''").fetchone()[0]
    body = f"""<nav><a href="manifest.json">Acquisition receipt</a></nav>
    <p>Ledger <code>{path.name}</code> · {esc(stats['updated'])}</p>
    <section><h2>{stats['rows']:,} payment rows · {stats['direct_ids']:,} direct contract IDs</h2>
    <p>{units:,} paying unit labels after ignoring ASCII case. Only a single 25-digit ID enters direct comparisons.
    Other identifiers remain unallocated. Blank IDs stay in the ZIP.</p>"""
    body += table(["Identifier format", "Rows"], ((words(k), f"{v:,}") for k, v in sorted(stats["kinds"].items())))
    body += "<h2>Direct lines by document check</h2>"
    body += table(["Document status", "Rows"], ((words(k or "no_hold"), f"{v:,}") for k, v in held))
    body += f"""<p>Repeated documents are checked within a paying unit across contract-bearing rows only.
    A single ID can cover several parties or units. The index preserves {stats['multi_vendor_ids']:,}
    IDs with multiple vendor IDs and {stats['multi_agency_ids']:,} with different raw agency labels.</p></section>
    <section><h2>Same-day comparisons</h2><p>{stats['repeat_groups']:,} equal positive amount groups across
    {stats['repeat_ids']:,} IDs with distinct documents. Installments or standard prices can produce this pattern.
    The screen includes held lines. Inspect the purpose and invoice period before drawing conclusions.</p>
    <code>python3 -m nyfi state-find --ledger {path.name} --repeat</code></section>"""
    page(path / "index.html", stats["member"][:-4], body, workspace=root)
    print("State ledger", path.name, "·", stats["rows"], "rows ·", path / "index.html")


def payments(rows):
    return table(["ZIP line", "Paid", "Document", "Amount", "Payee", "Purpose", "Check"],
                 ((p["line"], p["paid"], p["voucher"], cash(p["cents"]), p["payee"], p["purpose"],
                   ("Repeat · " if p.get("repeat") else "") + words(p["hold"] or p.get("timing", "direct")))
                  for p in rows))


def search(root, lid, *filters):
    path, m, conn = state_ledger.connect(root, lid)
    with closing(conn):
        data = state_ledger.find(conn, *filters)
    data.update(ledger=path.name, year=m["options"]["year"])
    items = data["items"]
    body = f"""<nav><a href="index.html">Ledger {path.name}</a><a href="search.json">Full fields</a></nav>
    <p>{len(items)} results starting at offset {data['offset']}.
    {"More results available with --offset " + str(data['offset'] + len(items)) if data['more'] else "End of results."}</p>"""
    if data["contract"]:
        body += payments(items)
    else:
        body += "<p>For shared IDs, use the payment view to check all agency and vendor labels.</p>"
        body += table(["Contract ID", "Unit", "Payee", "Lines", "Repeat groups", "Credits", "First", "Last"],
                      ((i["contract"], i["agency"] if i["agencies"] == 1 else "Multiple",
                        i["payee"] if i["labels"] == i["vendors"] == 1 else "Multiple",
                        i["rows"], i["groups_found"], i["credits"], i["first_day"], i["last_day"]) for i in items))
        body += f"<p><code>python3 -m nyfi state-find --ledger {path.name} --contract FULL_ID</code></p>"
    atomic(path / "search.json", encode(data), replace=True)
    page(path / "search.html", data["contract"] or "State contract search", body, workspace=root)
    print(len(items), "results ·", path / "search.html")


def contract_report(items):
    counts = sum((Counter(i["timing"]) for i in items), Counter())
    body = "<p>Dates use the published approvals available by payment day. An issue date can follow the work. " \
           "Check service dates, extensions, adjustments and closeout. Repeats can reflect standard rates. " \
           "Current terms and lifetime spending are separate from fiscal-year payments.</p>"
    body += table(["Timing check", "Payment lines"], ((words(k), v) for k, v in sorted(counts.items())))
    for i in items:
        c, detail = i["contract"], i["detail"]
        fields = detail.get("fields", {})
        label = ", ".join(words(v) for v in i["issues"]) or "Aligned"
        body += f"""<details id="c{c['contract']}"><summary>{esc(label)} · {esc(fields.get('Contract Number'))}
        · {esc(c['payee'] if c['labels'] == 1 else 'Multiple payees')} · {c['rows']} rows · {len(i['repeats'])} repeat groups</summary>
        <p>Full ID <code>{c['contract']}</code><br>Paying unit · {esc(c['agency'] if c['agencies'] == 1 else 'Multiple')}
        <br>OSC agency · {esc(fields.get('Agency Name'))}<br>Contract vendor · {esc(fields.get('Vendor Name'))}
        <br>Current amount · {cash(detail.get('current'))} &nbsp; Lifetime spending · {cash(detail.get('lifetime'))}</p>"""
        if detail.get("events"):
            body += table(["Approval", "Start", "End if stated", "Change", "Description"],
                          ((e["approved"], e["start"], e["end"], cash(e["change"]), e["description"])
                           for e in detail["events"]))
        else:
            body += "<p>Transaction sequence unavailable or unresolved. Check the retained source.</p>"
        body += "<h3>Payments</h3>" + payments(i["payments"][:500])
        if c["rows"] > 500:
            body += "<p>First 500 lines shown. See the complete JSON or use state-find with an offset.</p>"
        body += "</details>"
    return body


def ogs_row(i):
    s = i["source"]
    extra = ""
    if "remaining_lines" in i:
        extra = "Unused lines " + (", ".join(map(str, i["remaining_lines"])) or "none")
        if "remaining" in i:
            extra += " · OSC minus OGS " + cash(i["difference_cents"])
    if "documents" in i:
        extra = " / ".join(" + ".join(str(p["line"]) for p in doc) for doc in i["documents"])
    if "observed" in i:
        extra = "OSC label · " + i["observed"]["payee"] + " · " + i["observed"]["agency"]
    p = i.get("candidate")
    if p:
        extra = p["paid"] + " · " + p["voucher"]
    return (s["row_id"], s.get("contractnumber"), s.get("vendor"), s.get("quarter"),
            cash(cents(s.get("paymentamount"))), ", ".join(map(str, i.get("amount_lines", []))) or "—", extra)


def ogs_report(r):
    groups = defaultdict(list)
    for i in r["items"]:
        groups[i["status"]].append(i)
    body = "<p>OGS construction and professional services payments. Coverage is limited to the returned " \
           "quarters. OSC adjustments can change amounts. Expand a category to inspect the source rows.</p>"
    body += table(["Fiscal quarter present", "OGS rows"], sorted(r["quarters"].items()))
    for k, explanation in WHY.items():
        if groups[k]:
            body += f"""<details id="{k}"><summary>{words(k)} · {len(groups[k]):,}</summary><p>{explanation}</p>"""
            body += table(["OGS row", "Contract", "Vendor", "Q", "OGS amount", "Same amount ZIP lines", "Context"],
                          map(ogs_row, groups[k])) + "</details>"
    return body


def render(root, cid):
    path, r = state_checks.replay(root, cid)
    lid, year = r["ledger"], r["year"]
    title = "Capital payment comparison" if r["mode"] == "ogs" else "Contract history comparison"
    body = f"""<nav><a href="../../ledgers/{lid}/manifest.json">Ledger receipt</a>
    <a href="manifest.json">Comparison receipts</a><a href="results.json">Full results</a></nav>
    <p>April {year} – March {year+1} · Ledger {lid} · Check {path.name} · Revision {r['revision']}</p>"""
    body += ogs_report(r) if r["mode"] == "ogs" else contract_report(r["items"])
    atomic(path / "results.json", encode(r), replace=True)
    page(path / "review.html", title, body, workspace=root)
    print("State comparison", path.name, r["statuses"], path / "review.html")
