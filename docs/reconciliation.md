# Contract and payment reconciliation

This is a follow-up to screening. The first implementation covers registered NYC CT1 expense contracts and their reported prime spending. A separate history check compares annual and cumulative amounts for state authorities. No payment is inferred from a notice or from a state procurement total.

All follow-ups have immutable-by-convention receipts under `private/checks/CHECK_ID/`. The request, time, SHA-256 and underlying response support offline replay. Keep these directories and `private/objects/` together. The original screen, lead IDs and human reviews remain separate. A check never closes a lead.

## Check NYC records

Use [the NYC Comptroller's public data feeds](https://www.checkbooknyc.com/data-feeds). The [Contracts](https://github.com/NYCComptroller/Checkbook/blob/master/source/web/modules/custom/checkbook_api/src/HTMLDocumenation/contracts.html) and [Spending](https://github.com/NYCComptroller/Checkbook/blob/master/source/web/modules/custom/checkbook_api/src/HTMLDocumenation/spending.html) references describe the XML requests. Respect usage limits. Each registry request goes to the city with an agency code and fiscal year. Each spending request sends one contract identifier. Never give the public API local case notes.

1. Use `python3 -m nyfi runs` to choose a live run containing NYC notices. Determine the three-digit agency code and **city fiscal year of registration**. This can differ from the notice calendar year.
2. Run `python3 -m nyfi register --run RUN_ID --agency CODE --year YEAR`. The output gives a registry check ID. Inspect its `results.json`. The `links` map is keyed by notice row ID and gives candidate financial document IDs. The `contracts` map includes registration version, purpose, original and current amounts, term and spending to date. These source amounts are dollar strings.
3. Check the contract purpose, lot, terms, buyer and vendor. Choose one to ten eligible CT1 IDs from this registry. Run `python3 -m nyfi payments --register REGISTER_CHECK_ID CONTRACT_ID`. Separate multiple IDs with spaces. The payment check has its own ID. Inspect the per-contract `results` map. Monetary fields ending in `_cents` are integers. Offsets identify zero-based transaction positions in the hashed XML response.
4. Rebuild the board with `python3 -m nyfi report --run RUN_ID`. Select **With checks** to see the follow-ups. The board displays linked leads only. Registry and payment JSON also cover selected records outside the review queue.
5. Recompute an individual check offline with `python3 -m nyfi reconcile CHECK_ID`. Use `python3 -m nyfi verify` to verify the raw inputs. Rebuilding replaces derived outputs. Save the code revision and important copies separately.

### Reading a notice comparison

The first three PIN digits select a comparison cohort only. A different prefix can exclude a valid notice. The current importer requires one prime row for the CT1 document and agency, a version number, valid term, registration date and party labels. It excludes sub-vendor projections, duplicate prime versions and other document classes. It rejects unsuccessful, malformed, truncated and potentially capped responses. A response at the 999-row limit requires a narrower strategy before analysis. The adapter does not page over changing Checkbook data.

A notice candidate needs matching buyer and vendor labels, a registration 0–90 days before publication and a positive original amount that agrees exactly or rounds half-up to the notice's whole dollars. The buyer can omit a leading “Department of”. Whitespace and case are normalized. These are research choices. Name agreement alone does not establish identity.

| Output | Meaning |
| --- | --- |
| `aligned` | One candidate also has the same PIN and is not reused by another aligned notice in this comparison. Verify the scope before attribution. |
| `pin_conflict` | A candidate agrees on other criteria, but its PIN differs. Never silently transfer its payments to the notice. |
| `ambiguous` or `shared_registration` | Several candidates or notices compete for a link. Inspect the underlying records. |
| `unmatched` or `insufficient` | The selected query and available fields do not support a link. Check coverage and missing fields. |

### Reading a payment comparison

The payment join uses the **exact registered financial document ID**, matching agency and prime payee labels, contract spending category and explicit non-subvendor status. The comparison sums signed cents, retains reversals and preserves multiple distribution lines under a document. Lines sharing a document, date, value, payee, contract, agency and the same projected distribution fields are held together. An amount appearing multiple times can be legitimate. Obtain distribution IDs before accepting or dropping those lines.

- `balanced` means accepted lines total the registration's reported spending to date. These are two views of a financial system. This result cannot establish that goods were delivered or that an invoice was authorized.
- `no_rows` means the API returned no lines and the registration reports zero spending. Later activity is possible.
- `difference` means the accepted total differs from reported spending. Check as-of dates, version changes, corrections and missing classifications.
- `review` means the registration total is unavailable or some lines are unsafe to count. Inspect `held`, `accepted`, `raw_cents` and `accepted_cents`. A raw sum that balances can still contain indistinguishable rows.

An issue date outside the contract term is annotated. Payment timing and service dates differ. Obtain invoices and performance records before concluding anything about timeliness. The API does not supply a complete amendment history, reliable distribution IDs for every citywide row or invoice-level verification.

## Compare prior state filings

Run `python3 -m nyfi history --run RUN_ID LEAD_ID` with one to ten state `total` leads. The query sends public authority names and a bounded range of fiscal years to [Open NY](https://data.ny.gov/d/ehig-g5x3). The limit is 10,000 records with a truncation check. The previous filing is a candidate only if buyer, vendor, description, award date and adjacent fiscal year end agree. When both transaction numbers exist they must agree too. A missing identifier limits confidence.

Compare the change in cumulative expenditure to annual spending. Repeated annual figures, unchanged cumulative spending and annual amounts equal to stated contract values merit unit and period checks. Restatements, reporting errors and changes of scope can all break this arithmetic. Never use the history check as independent confirmation of payment.

## Preserve independent source documents

Save the original document, a separate UTF-8 observation with page numbers and a JSON receipt in `private/`. A receipt must include the public HTTPS `url`, time of retrieval with timezone in `retrieved`, byte count in `size` and lowercase `sha256`. Capture these at acquisition. Keep the original source URL, final URL and relevant response headers. Leave out credentials and unrelated personal details.

```sh
python3 -m nyfi reference LEAD_ID --run RUN_ID --document private/source.pdf --receipt private/receipt.json --note-file private/observation.txt
python3 -m nyfi report --run RUN_ID
```

The command validates the supplied size and digest and preserves the bytes. It does not independently authenticate a user-provided receipt. Observations and source URLs appear on the private board. They are separate from review notes and are not sent through the read-only MCP tools or automatically included in a packet. Review and attach necessary evidence explicitly before any external disclosure.
