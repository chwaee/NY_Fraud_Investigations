# New York State agency payments

Use this workflow to follow an agency payment from a line in the [Open Book New York payment export](https://wwe2.osc.state.ny.us/transparency/checkbook/chkbkMain.cfm) to a published contract and its amendments. A second comparison covers [OGS design and construction payments](https://data.ny.gov/d/rb9h-9fit). Both publishers describe government activity. Agreement is useful for checking the data, without establishing that a particular invoice was proper or that a service was delivered.

**Scope matters.** The [Comptroller explains the limits on spending data for public authority contracts](https://www.osc.ny.gov/public-authorities/state-authority-contracts-open-book-ny). Keep PARIS filings, city registration IDs and state agency payments separate. A matching name or short contract number cannot bridge them. The state payment checks have their own revision, independent of the procurement screens.

## Collect one fiscal year

Use the **starting year**. For example, 2023 selects April 2023 through March 2024 under the [state fiscal calendar](https://www.osc.ny.gov/state-agencies/gfo/chapter-xv/xv2-fiscal-year-period). Prefer a completed year. A published export can omit or revise records. The reported row count only checks the file against its own header.

```sh
python3 -m nyfi state-ledger --year 2023
```

This sends one request for the annual ZIP to OSC. For an existing local export use `--archive private/annual.zip`. A local import records the import time. An optional `--receipt private/receipt.json` must supply the original OSC export URL, SHA-256, byte size and matching annual form parameters. Preserve the retrieval time and response headers. The importer checks consistency and cannot authenticate an outside receipt.

The CLI prints the ledger ID and offline summary path. Allow several hundred MB per year for the ZIP, SQLite and build space. Original downloads under `private/objects/` can include unrelated people and payments. Protect the whole folder. The tool checks the ZIP member, year, schema, row count and bounds before installing the index. It processes rows without extracting the text member to disk.

## Search locally

Replace uppercase placeholders with local IDs. Supply a literal substring in a private UTF-8 text file to find a payee, agency or document. This keeps those labels out of shell history. SQLite ignores ASCII case. The default output lists up to 50 contracts, ordered by full ID. Change pages with `--limit` and `--offset`.

```sh
python3 -m nyfi state-find --ledger LEDGER --repeat
python3 -m nyfi state-find --ledger LEDGER --query-file private/query.txt
python3 -m nyfi state-find --ledger LEDGER --contract FULL_ID
```

Open `private/ledgers/LEDGER/search.html`. Each search replaces that view and its JSON. Capture receipts and source bytes stay separate. The index contains every row with a nonblank contract reference, including unassigned references. The SQLite tables are `payments`, `contracts` and `repeats`. A ZIP line is the one-based physical line in its text member, including seven header lines.

### Matching revision 1

- Keep the full 25-digit ID as text, including leading zeros. Leave composite references, mixed spending, lists of contracts and unknown formats unallocated. Blank references remain in the ZIP. A direct reference links a payment line to an ID. It does not establish the contracting party or authorization.
- Preserve signed integer cents. Raw totals can include repeated documents and skip unknown amounts. Hold lines missing a required party, amount or document and those reusing a document within a paying unit in the indexed year. The document check ignores ASCII case in the unit. It covers contract-bearing rows only. Never infer an invoice count from a line count.
- The repeat screen groups the same ID, paying unit, vendor ID, payee label, day and positive cents across at least two distinct nonblank documents. It uses exact trimmed labels and includes held lines. Compare service periods, standard rates, installment schedules, credits and later corrections. No automatic loss or duplicate-payment estimate is made.

## Compare contract histories

```sh
python3 -m nyfi state-match --ledger LEDGER --sample
python3 -m nyfi state-match --ledger LEDGER FULL_ID
```

These commands send **public contract IDs** to the [OSC contract portal](https://wwe2.osc.state.ny.us/transparency/contracts/contractsearch.cfm). Use one to twelve IDs from the specified ledger. Retrievals are sequential with a pause. The optional sample selects up to eight repeat and four comparison IDs, with distinct agency labels, ordered by SHA-256 of the full ID within each group. Eligibility requires 4–70 rows, one raw unit, one vendor ID and label, distinct documents, complete fields and no credits. This deliberately small sample cannot estimate prevalence.

The page must echo the full agency ID. Unit and vendor labels must agree after normalizing whitespace and case. Multiple parties, unrecognized histories, unclear approval order and amounts that fail to reconcile the original plus changes to the current value hold back timing checks. A blank amendment end retains the last stated end. A subsequent extension covering an earlier payment is shown separately. Published approval dates are a proxy for what was recorded by payment day. Verify effective terms, performance dates and closeout before interpreting timing. Fiscal-year payments and lifetime spending have different scopes.

## Cross-check capital payments

```sh
python3 -m nyfi state-ogs --ledger LEDGER
python3 -m nyfi state-trace --ogs CHECK --ledger LEDGER
```

The first command sends a fiscal-year filter and field selection to Open NY. It rejects duplicate row IDs and results over 25,000 rows. Inspect the returned quarters and retrieval dates. OGS records cover a particular program and may omit adjustments such as interest or liens, as described in the [dataset metadata](https://data.ny.gov/api/views/rb9h-9fit).

One-to-one candidates require a unique full ID, signed cents and fiscal quarter combination on **both** sides, a matching OGS unit and vendor label, and a usable state document. The OGS extract lacks a shared voucher ID. A shortened payee label, even an exact prefix, remains a separate question. Multiple possible matches are left open.

If no exact in-quarter line exists, check whether all indexed lines of a single agency document have the same ID, vendor, date and positive amounts summing to the OGS figure. Report a possible split separately. For example, two lines of $4 and $6 on one document may explain a $10 entry. Lines on unrelated documents cannot qualify. The program never searches arbitrary subsets. For unresolved amounts, a single remaining same-party line after excluding one-to-one candidates provides a difference for review only.

The optional offline trace uses the OGS check ID and any saved ledger, including a neighboring year. For an unresolved amount with one known OSC vendor ID, it searches **all** payment lines for that ID and amount, plus indirect mentions of the contract for that vendor. It records counts and up to 50 line references per OGS row in `trace-LEDGER.json`. The trace never assigns a payment. A missing hit can reflect adjustments, coverage, a changed vendor ID or aggregation.

## Reproduce a comparison

Open `private/state_checks/CHECK/review.html`. The JSON includes the details and payment citations. For a contract comparison the HTML shows at most 500 lines per ID. Find the ledger and comparison receipts via the links. Use the SHA-256 in each receipt to locate the corresponding original under `private/objects/`. Inspect untrusted HTML as text. Keep research and any extracts private.

```sh
python3 -m nyfi state-replay CHECK
python3 -m nyfi state-index --ledger LEDGER
python3 -m nyfi verify
```

Replay regenerates comparison JSON and HTML without a network request. Index rebuild verifies the original ZIP and checks the stored statistics. Verification checks original captures, the derived index digest, comparison JSON when present and saved trace calculations. HTML and search views are disposable. Local hashes can detect changes against a trusted copy. Preserve original receipts and independent backups. These checks provide no independent timestamp or guarantee of legal admissibility.
