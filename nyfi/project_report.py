"""Offline project context with explicit limits on identifiers, dates and source independence."""
import os

from . import projects
from .html_report import esc, link, page, table, words
from .state_report import cash
from .store import atomic, encode


def _capture_link(root, current, kind, capture, label):
    folder = root / kind / capture
    target = folder / ("review.html" if (folder / "review.html").is_file() else "manifest.json")
    return link(os.path.relpath(target, current), label)


def render(root, capture_id):
    path, data = projects.replay(root, capture_id)
    body = '<nav><a href="manifest.json">Source receipts</a><a href="results.json">Full fields</a></nav>'
    body += "<p>OGS publications supply project context. A formatted short number and an agreeing label " \
            "do not establish legal identity, payment authorization, service delivery or misconduct. " \
            "Award, approval, execution and effective dates can differ. These registers and OGS payment " \
            "data share a publisher and may share underlying systems.</p>"
    if data["mode"] == "register":
        body += f"<h2>{esc(words(data['source']))}</h2><p>Retrieved {esc(data['retrieved'])}. " \
                f"Source update text {esc(data['source_updated'] or 'not provided')}. " \
                f"Decoder {esc(data['decoder'])}.</p>"
        original = data["items"][0]["source_sha"]
        body += f'<p><a href="../../objects/{original}" download="retained-register.html">Download retained source HTML</a></p>'
        coverage = data["coverage"]
        if coverage["scope"] == "published_award_window":
            body += f"<p>Published award window {esc(coverage['start'])} through {esc(coverage['end'])}. " \
                    "This rolling list is incomplete for older awards.</p>"
        else:
            body += "<p>This is the publisher's current active-contract list. A listing does not prove " \
                    "eligibility or activity on a historical payment date. Expired dates may remain listed.</p>"
        body += table(["Item", "Source row", "Number", "Vendor", "Project or facility", "Awarded", "Expiry", "Award amount"],
                      ((n, item["table_row"], item["number"], item["vendor"], item["description"],
                        item["awarded"], item["expires"], cash(item["amount_cents"]))
                       for n, item in enumerate(data["items"])))
    elif data["mode"] == "crossref":
        body += "<p>" + _capture_link(root, path, "projects", data["register"], "Retained project register") + "</p>"
        body += "<p>Number formats generate candidates only. A missing number applies to this selected " \
                "register and its publication window. Every history remains separate. No payment is assigned " \
                "and no entity is merged.</p>"
        body += table(["Outcome", "History rows"], ((words(k), v) for k, v in sorted(data["statuses"].items())))
        for item in data["items"]:
            body += f'<details><summary>{esc(item["number"])} · {esc(words(item["status"]))}</summary>'
            body += f'<p>Full ID {esc(item["full_contract"])} · {esc(item["vendor"])}. '
            body += _capture_link(root, path, "state_checks", item["history"], "Contract history") + "</p>"
            body += f'<p>OSC original approval {esc(item["original_approval"])}. ' \
                    f'Effective start {esc(item["effective_start"])}.</p>'
            body += table(["Register item", "Number", "Vendor", "Label agrees", "Award date", "Expiry"],
                          ((candidate["item"], candidate["number"], candidate["vendor"], candidate["label_agrees"],
                            candidate["awarded"], candidate["expires"]) for candidate in item["candidates"]))
            body += "</details>"
    else:
        body += "<h2>Source response held</h2><p>The retained response could not be accepted as a register. " \
                "Inspect its receipt and original locally. It supplies no accepted project evidence.</p>"
    atomic(path / "results.json", encode(data), replace=True)
    page(path / "review.html", "OGS project context", body, workspace=root)
    return path / "review.html"
