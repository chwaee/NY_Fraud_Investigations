# Public oversight context

Use the oversight workflow to compare saved state agency payments with published responsibility records and selected Comptroller audits. It uses free public sources, local files and deterministic comparisons. No inference server is needed.

These checks have their own revision 1. The original procurement and state payment screens retain their existing revisions. An oversight result records a potential name or date relationship. Confirm identity, scope, contract terms and later changes before interpreting it.

## Capture responsibility records

```sh
python3 -m nyfi oversight-registry
python3 -m nyfi oversight-match --registry SNAPSHOT --ledger LEDGER
```

The first command captures the [OGS non-responsibility list](https://ogs.ny.gov/debarred-and-non-responsible-entities) and every page of the unfiltered [DOL debarment search](https://apps.labor.ny.gov/EDList/searchPage.do). It checks the advertised count and page sequence and stops if the schema, scope or count changes. Pagination uses an ephemeral session cookie. Cookies, contact fields and tax identifiers are excluded from receipts and displayed results. The original HTML, including those fields, stays in the private object store.

The second command runs offline against a [saved state ledger](state-payments.md). It compares the OGS primary name and DOL employer or DBA field with every payee label in the contract-bearing index. Blank contract references remain outside this comparison. Names inside OGS address cells may contain additional aliases that the adapter does not extract.

Names agree either after case and whitespace normalization or after replacing punctuation with word separators. Every word and legal suffix must remain. For example, **Imaginary Field, Inc.** can produce a punctuation candidate for **Imaginary Field Inc**. **Imaginary Field Corporation** stays distinct. Separate vendor IDs and source determinations remain separate. No tax identifier is compared with an OSC vendor ID.

The report shows dates before the listed start, exactly on a boundary, within an explicit interval, after a listed end or after a determination without an end date. A determination with no end date has unknown duration for this analysis. The current snapshot cannot establish historical clearance. Missing name matches do not exclude aliases, successors, subcontractors, changed IDs or listings elsewhere.

The [OGS guidance](https://ogs.ny.gov/debarred-and-non-responsible-entities) explains that a non-responsibility determination can require a waiver for a new award. DOL restrictions can have a specific public work scope. Payments can concern earlier work or contracts. Preserve those distinctions.

## Inspect original approvals

Retrieve a bounded group of public histories with the existing `state-match` command, then compare them offline.

```sh
python3 -m nyfi state-match --ledger LEDGER FULL_ID
python3 -m nyfi oversight-awards --match MATCH --histories HISTORY
```

Only a single aligned history for a direct ID supplies original approval and effective start dates. Shared parties, unknown histories, indirect references and competing snapshots stay in review. Original approval can differ from award, execution, effective start and service dates. A date after a determination raises a question about identity, scope, the original award and any waiver. The software has no waiver register.

## Build an audit library

```sh
python3 -m nyfi audit-index
python3 -m nyfi audit-capture --urls-file private/audit-urls.txt
python3 -m nyfi audit-documents --library LIBRARY
```

Discovery captures public report links from OSC’s [recent releases](https://www.osc.ny.gov/state-agencies/audits/new-releases) and [agency index](https://www.osc.ny.gov/state-agencies/audits/by-agency). Coverage is partial. These pages do not constitute a search of the complete archive.

Choose one to twelve OSC report page URLs in a private UTF-8 file, one per line. The adapter accepts report pages on the official origin with dated audit paths. It preserves their summary bodies, agency labels, publication dates and attachment links. Look for related follow-ups and agency responses when selecting the library. Capture them together so that corrective actions remain visible.

PDF collection downloads every qualifying audit attachment linked by that library, up to 24 PDFs and 12 MB per file. It requires the optional system executable `pdftotext` from Poppler. Python dependencies remain standard library only. No installation is performed. The original PDF, extracted text, executable version and extraction arguments are preserved. Replay reads those retained bytes without rerunning the extractor. PDF page numbers are one-based and can differ from printed page labels. Scans may have little searchable text. Inspect the originals.

```sh
python3 -m nyfi audit-find DOCUMENTS --query-file private/audit-query.txt
python3 -m nyfi oversight-context --ogs CHECK --registry SNAPSHOT --library LIBRARY --documents DOCUMENTS --histories HISTORY
```

Literal audit searches ignore case and normalize whitespace, with word boundaries. The context command checks unresolved OGS amounts against full OGS and saved OSC vendor labels and available short contract numbers. Short numbers can recur. A literal reference requires human identity review. A missing reference applies only to the selected summary pages and extracted PDF text. It gives no assurance about other reports. Program-level audit findings can help frame questions without establishing a connection to a transaction.

## WCB searches

```sh
python3 -m nyfi oversight-wcb --ogs CHECK
```

WCB requires a criterion. This command submits the full public vendor labels from an OGS comparison with one to twelve unresolved vendor names. It preserves each query and response, accepts an explicit empty result and holds unexpected or oversized responses. A missing result covers the exact query at retrieval time. Review aliases and scope before treating any listing as relevant. This search provides no complete WCB snapshot or federal exclusion search.

## Preserve and replay

All outputs stay under `private/oversight/CAPTURE/`. Source receipts link original SHA-256 objects. Registry citations use a one-based source row number. PDF references include the original PDF hash, extracted-text hash and PDF page.

```sh
python3 -m nyfi oversight-replay CAPTURE
python3 -m nyfi verify
```

Replay replaces the derived report and JSON. Verification checks capture identities, source bytes, complete registry pagination, document extracts and saved comparison results. Historical reproduction requires retaining the matching software revision. Protect the private directory and backup inventory as described in the [privacy guide](privacy.md).

For an authorized local agent, the [MCP server](mcp.md#optional-oversight-access) can expose saved captures and literal audit searches. Each tool reads locally without acquisition or index creation. Model output remains separate from the evidence.
