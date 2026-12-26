# Iteration plan

Keep the software runnable on one computer with no routine hosted inference or paid infrastructure. Start with a small, repeatable audit of the method. No recurring jobs are installed.

| Cycle | Work | Completion check |
| --- | --- | --- |
| 1 · Calibrate | Sample leads across each screen and compare with unflagged rows from the same period. Record ordinary explanations, data errors, unresolved items and evidence quality. | Document sample selection, denominators and observed outcomes per rule. No estimate of fraud prevalence. |
| 2 · Reconcile | Pick one authority and program with stable identifiers. Match executed contracts, amendments, invoices and payments. | Hand-check matches and unmatched records. Document one-to-many relationships and distinguish obligation, award and disbursement. |
| 3 · Expand | Evaluate [MTA procurement](https://data.ny.gov/d/twsw-2mqa), [capital project payments](https://data.ny.gov/d/rb9h-9fit) and [community development block grant contracts](https://data.ny.gov/d/n9bu-8eic). | Add one adapter after checking terms, coverage, keys, refresh dates and privacy. Include an invented counterexample and field drift tests. |
| 4 · Measure | Backtest against published audit findings and documented benign cases without using outcome labels to generate leads. | Compare screens on held-out periods. Keep counts of missing data, unresolved reviews and review time. |
| 5 · Harden | Add revision-aware snapshots, independent manifest copies, redaction review and reproducible release manifests. | Restore on a second machine. Compare results and reconstruct one citation from the retained bytes. |
| 6 · Evaluate local assistance | Benchmark the catalog tags and test extraction of clause references on a small, authorized set of public contracts. | Require quotes and page references. Measure error and abstention rates against human labels before expanding. |

## Suggested cadence

The [state payment workflow](state-payments.md) supports testing the second and third cycles using OSC ledgers, contract changes and OGS capital payments. The next calibration should compare matched and held rows across fiscal years. Measure how often a document split, quarter boundary or payee label explains a discrepancy. Preserve equivocal results and keep an unseen period for evaluation.

The [oversight workflow](oversight.md) adds a current responsibility snapshot and selected audit material. Prioritize entity verification, the original award and any public waiver record when dates overlap. Expand the audit library with follow-ups and agency responses. Track whether an audit supplies transaction evidence or only broader program context.

The [county and evidence workflow](county-evidence.md) adds county-issued reports, exact quotation checks, separate evidence assessments and review checkpoints. Extend county coverage one publisher at a time. Validate identity and reporting periods against underlying purchases before treating audit narratives as transaction evidence. Measure extraction gaps and preserve management responses.

The [local workbench](workbench.md) makes retained captures, pending PDFs and extraction gaps visible together. Use its cross-library search to build reproducible citations. The next data-quality experiment should compare original PDF tables and scanned pages with extracted text, recording omissions and corrections while preserving extraction versions. Keep global search scope separate from payment reconciliation and model suggestions.

The [OGS project registers](projects.md) add award-window and current consultant context. Test proposed number conventions against originals before treating them as links. Prioritize the underlying invoice, payment adjustment and exact legal entity over additional name matches. A fresh download with unchanged bytes does not expand coverage.

- Weekly, inspect a small queue and run a focused catalog search. Recheck source freshness before downloading again. Avoid repeated downloads of annual data.
- Monthly, review the highest-cost sources and false positives, check storage and verify a backup. Log changes and close explained leads.
- Spend development time on one failure mode at a time. Use synthetic cases in public code review. Change a rule only with a reproducible test, a version increment and documented tradeoffs.

Hosting costs can remain zero with this design. Budget separately for storage, backups, electricity and possible records fees. Do not deploy a public case database.
