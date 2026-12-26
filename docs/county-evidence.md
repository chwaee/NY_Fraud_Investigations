# County audits and evidence review

The county workflow supplements state agency records with audits of county-related entities and reports issued by a county comptroller. The evidence workflow records a specific statement, exact citations, alternative explanations and acquisition questions. It has no fraud probability score.

County adapter revision 1 and evidence method revision 1 are separate from existing screening rules. Earlier procurement, payment and oversight results retain their original semantics.

## Discover and retain county material

```sh
python3 -m nyfi county-index --source osc --pages 2
python3 -m nyfi county-index --source erie
python3 -m nyfi county-find INDEX --query-file private/query.txt
python3 -m nyfi county-capture --index INDEX --urls-file private/county-urls.txt
python3 -m nyfi county-documents --library LIBRARY
```

Replace uppercase placeholders with capture IDs printed by the commands. Search files contain a literal phrase. Selection files contain one captured report URL per line. Choose up to twelve reports from the specified index.

The [OSC local audit index](https://www.osc.ny.gov/local-government/audits) publishes a county class filter. A result can also be classified as an industrial development agency, local development corporation or court-and-trust audit. NYFI preserves the displayed classes. The adapter captures one to eight pages and records whether another page was advertised. Archive coverage remains partial. Repeated report URLs across pages stop collection because a page or source revision may have been ignored.

[Erie County’s audit catalog](https://www4.erie.gov/comptroller/audits-and-reviews) supplies a second publisher. This is the initial county-issued adapter. It does not cover every county comptroller. An OSC audit about a county retains OSC as its publisher. A mirrored copy never establishes source independence.

Each successful capture retains the original bytes, URL, UTC retrieval time, status and selected response headers. County requests also write hashed acquisition receipts under `private/acquisitions/`. Unexpected successful response bodies are held for inspection. HTTP errors retain a bounded response excerpt with a truncation marker. Rate limits and transient server or transport errors receive at most two retries. Access denials are not retried. Review an unavailable source without bypassing its controls.

An accepted acquisition receipt records HTTP and file-format checks. The adapter must still validate the source layout before publishing a capture. Neither acceptance nor a valid layout establishes the truth of a source statement.

The PDF command uses the optional local `pdftotext` executable. It preserves the original PDF, extracted text, version and arguments. Already retained county PDFs are reused. Scans may extract poorly. Empty extractions stop collection. Nonblank pages preserve their original one-based PDF positions, including gaps for blank pages. An Erie link’s folder date is not promoted to a publication date. Unknown publication dates remain unknown.

## Analyze locally

```sh
python3 -m nyfi county-find DOCUMENTS --query-file private/query.txt
python3 -m nyfi county-crossref --documents DOCUMENTS --histories HISTORY
python3 -m nyfi county-replay CAPTURE
```

A query is 4–120 characters. Text search ignores case, normalizes whitespace and requires word boundaries. The cross-reference checks literal vendor labels, full IDs and available short numbers from saved state contract histories. Names and short numbers can recur across entities. A mention needs review of identity, transaction and period. A missing mention applies only to the selected extracted text.

Open `private/county/CAPTURE/review.html`. Item numbers are stable within that immutable capture and are distinct from PDF page numbers. Reports show publisher, source class, publication date when available, original SHA-256 and extracted-text hash. Search views are disposable. Original receipts remain separate.

Use the [local workbench](workbench.md) to see acquisition gaps and search retained county and state audit text together. Its result references can be used directly as claim citation locators. The global search keeps extraction versions separate and reports incomplete search coverage explicitly.

## Record a claim with a bounded period

Save a private JSON file with this structure. This invented example deliberately asks a question.

```json
{
  "statement": "Determine whether the sampled purchases have supporting procurement records.",
  "entity": "Invented County program",
  "period": {"start": "2020-01-01", "end": "2020-12-31"},
  "questions": [
    "Where is the published purchase-order register?",
    "Which public bid tab or contract belongs to each sampled purchase?"
  ]
}
```

```sh
python3 -m nyfi claim-create --record-file private/claim.json
```

The claim record has its own capture ID. Questions describe evidence still needed. The software does not submit requests or contact custodians.

## Link a retained passage

Save another private JSON file. Use the actual item number and a quotation present in that item.

```json
{
  "reference": {"kind": "county", "capture": "CAPTURE_ID", "item": 0},
  "quote": "A passage copied from the retained source",
  "stance": "context",
  "note": "Explain what this source supports and what it cannot establish.",
  "authorship": "agent_draft"
}
```

```sh
python3 -m nyfi claim-add CLAIM --record-file private/evidence.json
```

Accepted text sources are county summaries and extracted pages, plus the existing oversight audit summaries and PDF pages. For a saved state ledger payment, use `{"kind":"payment","capture":"LEDGER","line":8}`. The locator is the original ZIP line in the contract-bearing index. A payment quotation is matched against the displayed JSON fields. It must not be interpreted as an invoice or authorization.

The [project guide](projects.md#cite-project-and-capital-payment-rows) documents additional exact field citations from retained OGS project registers and capital payment entries. These sources provide bounded context and keep their original publisher and row locators.

Linking verifies retained bytes, capture identity, the source locator and an exact quotation after whitespace normalization. The evidence record pins the original object, extraction where applicable, publisher, source family, locator and quote position. Repeated occurrences are counted. An absent passage is rejected. Byte integrity and quotation presence establish reproducibility against the retained copy. They do not establish factual accuracy, legal identity, authorization or admissibility.

The positions are `supports`, `contradicts` and `context`. Preserve opposing records and management responses. A promise of corrective action can supply context without proving that corrective action occurred. Source families and publisher identities are counted separately from citation count. An original report and the response reproduced in its PDF share one original and one family.

Reports sharing a family or identical original bytes are grouped together, including mirrored copies. Different publisher identities still require a separate assessment of whether the underlying observations are independent.

## Review the dimensions separately

```sh
python3 -m nyfi claim-review CLAIM EVIDENCE --record-file private/review.json
python3 -m nyfi claim-report CLAIM
```

A review requires a note. It can update a position, authorship and any of these assessments.

| Dimension | Accepted statuses |
| --- | --- |
| Identity | `unreviewed`, `candidate`, `confirmed`, `conflict`, `not_applicable` |
| Time | `unreviewed`, `aligned`, `partial`, `outside`, `not_applicable` |
| Directness | `unreviewed`, `transaction`, `program_context` |
| Independence | `unreviewed`, `independent`, `shared_origin` |

Every supplied assessment requires a reason. For example, a review can contain `"assessments":{"independence":{"status":"shared_origin","reason":"Both excerpts appear in one audit PDF."}}`.

Authorship defaults to `agent_draft`. Only an explicitly supplied `human` value records a human-authored assessment. That label is self-reported and cannot authenticate a person. Drafts remain visible as drafts. Corrections append events and keep the earlier notes. The report distinguishes source facts, selected positions and recorded assessments. It highlights incomplete or conflicting reviews without calculating an overall confidence percentage.

## Checkpoint and verify

```sh
python3 -m nyfi claim-checkpoint CLAIM
python3 -m nyfi verify
```

A checkpoint preserves the claim manifest and event prefix in the content-addressed object store. Verification permits later appended reviews and detects deletion or alteration of checkpointed files. Keep a trusted copy of checkpoints and the backup inventory separately. Removal of every copy of a checkpoint cannot be detected by that missing checkpoint. Local timestamps and hashes supply no independent certification.

The whole private directory contains the source material, acquisition receipts, claim logs and checkpoints. Protect it together under the [privacy guidance](privacy.md). A clone of the public repository contains only software.

## Local agent access

Use the optional MCP startup flags `--live --research` to expose saved county excerpts and claim evidence status. The tools cannot collect records, append assessments or create a checkpoint. They exclude analyst notes, assessment reasons, acquisition questions and claim review history. The client may have separate filesystem capabilities and may forward tool output to a hosted model. The flag does not constrain the client itself.
