# From a screening result to a reviewable record

## Source register

| CLI source | Official publication | Unit and date filter | Main caveat |
| --- | --- | --- | --- |
| `state` | [Authorities Budget Office, state authorities](https://data.ny.gov/Transparency/Procurement-Report-for-State-Authorities/ehig-g5x3) | Reported procurement in a fiscal year. Filter by fiscal year end. | A transaction number can refer to an invoice or internal contract. |
| `local` | [Authorities Budget Office, local authorities](https://data.ny.gov/Transparency/Procurement-Report-for-Local-Authorities/8w5p-k45m) | Reported procurement in a fiscal year. Filter by fiscal year end. | Dollar fields can be text or absent. The feed lacks cumulative spending. |
| `nyc` | [DCAS, Recent Contract Awards](https://data.cityofnewyork.us/d/qyyg-4tf5) | City Record notice. Filter by publication start. | An award notice gives no proof of payment. PINs can recur. |
| `state-ledger` and `state-match` | [OSC Open Book](https://www.osc.ny.gov/open-book-new-york) | State agency payments by starting fiscal year and selected contract histories. | [State matching revision 1](state-payments.md#matching-revision-1) holds mixed references. Keep authority filings separate. |
| `state-ogs` | [OGS capital project payments](https://data.ny.gov/d/rb9h-9fit) | Construction and professional service payments by fiscal quarter. | Check quarter coverage, missing adjustments and ambiguous vouchers. |
| `oversight-registry` | [OGS responsibility list](https://ogs.ny.gov/debarred-and-non-responsible-entities) and [DOL search](https://apps.labor.ny.gov/EDList/searchPage.do) | Current snapshot and published determination or interval dates. | Names require entity review. [Oversight revision 1](oversight.md) is separate from procurement screens. |
| `project-capture` | [OGS construction and consultant registers](https://ogs.ny.gov/design-construction) | Rolling awards or a current active-contract list. | [Project revision 1](projects.md) supplies provisional number and party context. A listing cannot establish historical eligibility or payment authorization. |
| `audit-capture` | [OSC audits](https://www.osc.ny.gov/state-agencies/audits) | Selected summary pages, with optional attached PDF text. | Include follow-ups and responses. Absence from selected reports is inconclusive. |
| `county-index` | [OSC local audits](https://www.osc.ny.gov/local-government/audits) and [Erie County audit catalog](https://www4.erie.gov/comptroller/audits-and-reviews) | Bounded county-related listings and selected PDFs. | Preserve publisher and entity class. [County revision 1](county-evidence.md) has partial coverage. |

These sources cover part of New York public purchasing. They exclude many programs, businesses and transactions. The authority reports are self-reported. The [publisher's overview](https://data.ny.gov/api/views/8w5p-k45m/files/e3205bd6-e8c6-4114-8359-7be0b1899f3a?download=true&filename=ABO_ProcurementReportforLocalAuthorities_Overview.pdf) describes reporting thresholds, omissions and revisions. A reporting threshold is no basis for assuming a bidding requirement. Read the current [Open NY terms](https://data.ny.gov/d/77gx-ii52), [NYC Open Data terms](https://data.cityofnewyork.us/stories/s/Terms-of-Use/k9k7-3cje) and dataset-specific notes before collecting or sharing data.

Use public endpoints. Respect usage limits, access conditions, privacy requirements and denials. Do not bypass logins, blocks, fees or controls. The portal queries select narrow fields. The separate state ledger workflow retains a full annual export and selected contract pages. Free text and vendor labels can contain personal information.

## Interpret a run

The acquisition code orders by fiscal year end or publication date descending, then source row ID ascending. One extra row tests whether the requested cap excludes results. That row stays in the original response but is excluded from analysis. Paging is bounded, with duplicate-ID checks. A publisher can still change data between pages. Record the capture ID when citing results.

The source cards count eligible rows before group thresholds. A row needs a buyer, vendor label and reporting date. Name comparisons ignore case and extra whitespace. The software makes no fuzzy matches. Currency is parsed into integer cents. Empty fields, dashes and malformed values stay unknown. Only positive values enter the money comparisons.

| Screen | Selection criteria in revision 1 | First disconfirming check |
| --- | --- | --- |
| `total` | Cumulative spending if present, otherwise fiscal-year spending, exceeds contract value by at least 10% **and** $10,000. | Reconcile dates, units, amendments, change orders and the executed ceiling. |
| `market` | Noncompetitive authority contract. Annual spending exceeds reported market value by at least 25% **and** $10,000. Explanation field empty. | Compare quantity, period, scope and the underlying estimate. Check the justification file. |
| `bids` | Three or more distinct transaction numbers with exactly one bid each under the same authority, vendor label and fiscal year end, using the competitive method. | Map invoices to distinct solicitations. Check the bidder list and market structure. |
| `notice` | Same NYC agency, vendor label and PIN. At least two notice IDs and two different positive amounts. | Inspect lots, service areas, notice corrections, renewal periods and signed contracts. |

The cutoffs are research choices. They have no legal significance or validated error rate. A row can trigger multiple screens. Results are unranked by culpability. Never total the differences and call them losses.

## Follow up on a discrepancy

[Check registration, payment and prior-year records](reconciliation.md) before treating a screen as actionable. A repeated PIN may cover multiple lots or renewal terms. Check that a contract figure covers the same period as cumulative expenditure. Follow-ups preserve the original screening revision and appear separately on the private board.

## Preserve and reproduce

1. Save a dated record of who collected the material, purpose, access basis, machine clock source and any restrictions. Retain the code revision and local version. A capture records tool version, selected query, UTC time, response metadata, size and SHA-256.
2. Keep the entire `private/` directory together in a protected backup, including `objects/`, `checks/`, `runs/`, `catalogs/`, `reviews/`, `packets/`, `ledgers/`, `state_checks/`, `oversight/`, `county/`, `claims/`, `claim_checkpoints/`, `projects/` and `acquisitions/`. Retain original correspondence, attachments, receipt details, unmodified exports and any certifications separately. Record transfers, copies, redactions and changes in custody.
3. Run `python3 -m nyfi verify` before analysis and after restoring or copying. It checks present receipts and referenced bodies, review event links, supporting document hashes and packet checksums. It cannot detect deletion of an entire history or its tail without an independent inventory. Store dated manifests and their hashes separately under access control.
4. Rebuild a board and its disposable SQLite index with `python3 -m nyfi report --run RUN_ID`. This overwrites derived outputs with current rules. To reproduce historical results use the original software revision and retain the previous outputs separately. The database in the run directory has `records`, `leads` and `citations` tables. A citation locates a zero-based JSON array index in the exact hashed response. Do not rely on upstream row IDs persisting across revisions.

Checksums help detect changed bytes. Authenticity, completeness, lawful collection, hearsay and admissibility require separate assessment. The [New York courts' evidence guide, rule 9.01](https://www.nycourts.gov/judges/evidence/9-AUTHENTICITY/9.01_IN%20GENERAL.pdf) explains authentication. Consult qualified New York counsel about preservation, certification, restrictions and disclosure for an actual matter.

## Review, request and record contrary evidence

Confirm the legal entity and transaction using authoritative identifiers and dates. Recheck the publisher for updates. Seek independent evidence from the actual custodian. Two copies of one government feed have the same origin. Compare similarly situated procurements and document ordinary explanations with the same care as discrepancies.

Write a UTF-8 note in `private/note.txt` with reviewer, date, facts, record references, alternative explanations, gaps and next step. Use the board's IDs in these examples.

```sh
python3 -m nyfi review LEAD_ID checking --run RUN_ID --note-file private/note.txt
python3 -m nyfi packet LEAD_ID --run RUN_ID
```

A packet includes a summary, extracts with page receipts, review log, draft records request and checksum manifest. Review the draft against the [Committee on Open Government sample letters](https://opengovernment.ny.gov/system/files/documents/2020/09/freedom-information-law-sample-letters.pdf) and [FOIL guidance](https://opengovernment.ny.gov/freedom-information-law). Confirm the correct records access officer. Identify specific existing records, dates, identifiers and scope. Ask about costs first. A request itself may disclose investigative interests or identifying details. No request is submitted by the program.

To record a response, preserve the original unchanged and prepare a new note. In `private/origin.txt` capture custodian, request reference, receipt time, channel, original filename, restrictions and custody history. Use a regular file up to 50 MB.

```sh
python3 -m nyfi review LEAD_ID unresolved --run RUN_ID --note-file private/note.txt \
  --document private/response.pdf --origin-file private/origin.txt
python3 -m nyfi verify
```

Append corrections. Use one writer at a time. The latest event sets the disposition for an unchanged lead. A rule revision or changed cited row creates a new ID. Status choices are `open`, `checking`, `explained`, `unresolved` and `corroborated`. Corroboration concerns a factual discrepancy only. Document what was corroborated. Packets include all notes and provenance, including contrary evidence. Binary attachments require the explicit `--include-documents` option.

## Decide whether any referral is warranted

A packet is an internal draft. Do not refer a screen alone. If a material concern survives independent review, prepare a separate, minimized copy. Include a dated chronology, what each exhibit supports, the relevant rule or contract term, uncertainty, contrary evidence, prior contacts, unverified assumptions and a way to obtain originals. Exclude unrelated personal details and privileged or restricted material. Keep an inventory of exactly what was shared, when and with whom.

For New York public funds, confirm jurisdiction and current submission instructions with the [State Comptroller's Division of Investigations](https://www.osc.ny.gov/investigations). For NYC government matters see the [Department of Investigation](https://www.nyc.gov/site/doi/report/online-complaint-form.page). Confirm any direct prosecutorial referral with the appropriate office or counsel. No software action transmits a complaint.
