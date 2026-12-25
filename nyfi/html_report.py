"""Shared script-free HTML, escaping and accessible report components."""
from datetime import datetime, timezone
from html import escape
import os

from .store import atomic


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


def esc(value):
    return escape(str(value if value is not None else "—"))


def words(code):
    return code.replace("_", " ").capitalize()


def table(headers, rows):
    head = "".join(f'<th scope="col">{esc(h)}</th>' for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{esc(value)}</td>" for value in row) + "</tr>"
        for row in rows
    )
    if not body:
        body = f'<tr><td colspan="{len(headers)}">No recorded items.</td></tr>'
    label = esc("Data table with columns " + ", ".join(headers))
    return (
        f'<div class="table-scroll" role="region" aria-label="{label}" tabindex="0">'
        f'<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'
    )


def page(path, title, body, *, section="State agency records", workspace=None):
    home = ""
    if workspace is not None and (workspace / "index.html").is_file():
        href = os.path.relpath(workspace / "index.html", path.parent)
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
