# NYFI · New York public records review

NYFI helps researchers follow public money in New York. It captures selected fields from government open data portals, checks published figures for discrepancies and builds an offline review queue. Each lead includes the rule, source rows, plausible explanations and records worth requesting.

**A screen is a question.** These checks cannot establish misconduct, identify a legal entity from a name alone or calculate losses. There is no fraud score, public list of subjects or automatic referral.

## Start in the project directory

Use Python 3.11 or newer with SQLite support. No package installation, API key, model, web server or cloud account is required. The demo uses six invented records and has a separate workspace.

```sh
python3 -m nyfi demo
python3 -m nyfi --demo verify
```

Open `private/demo/review.html` in a browser. Select a lead and expand **Inspect source records**. The page works offline. All processing runs on the local machine.

## Open the research workbench

```sh
python3 -m nyfi workbench
```

Open **`private/index.html`** for capture navigation, county and state audit acquisition gaps and evidence review status. The [workbench guide](docs/workbench.md) explains verification scope and cross-library text search. The command uses retained records with no network or model calls.

```sh
python3 -m nyfi library-find --query-file private/query.txt
```

The query file contains a literal phrase. Results retain hashes, PDF pages and quote-ready capture references. Damaged audit captures block search unless an explicitly requested partial search is labelled. All views and searches stay private.

## Look for data and run the screens

Read the [source notes and terms](docs/field-guide.md#source-register) first. Search terms go to the public catalog. Use broad topics and keep case details out of queries.

```sh
python3 -m nyfi discover procurement
python3 -m nyfi discover grants --limit 15
python3 -m nyfi run
python3 -m nyfi verify
```

Open **`private/review.html`** for the most recently generated board. It includes source dates and coverage, filters, original field values, possible explanations and commands for recording a review or creating a packet. A link to a City Record notice goes online only when clicked.

| Command | Purpose |
| --- | --- |
| `python3 -m nyfi run --source local --year 2024 --limit 10000` | Screen local public authorities with fiscal years ending in 2024. |
| `python3 -m nyfi run --source nyc --year 2025` | Screen award notices published in 2025. |
| `python3 -m nyfi runs` | Find earlier capture IDs. |
| `python3 -m nyfi report --run RUN_ID` | Recompute one capture offline with the current rules. |
| `python3 -m nyfi packet LEAD_ID --run RUN_ID` | Write scoped working papers and a draft records request under `private/packets/`. |
| `python3 -m nyfi --help` | List all commands. |

Replace the uppercase IDs with values from the board. A plain run selects up to 5,000 rows **per source**, newest reporting period first, with a configurable ceiling of 50,000 per source. This bounded slice may omit other transactions and entire agencies. The system never adds award amounts together to estimate payments. [Read the rule definitions and validation plan.](docs/field-guide.md)

## Check contracts and payments

For **New York State agency payments**, use the [state payment guide](docs/state-payments.md). Index an annual OSC ZIP, search its full contract IDs offline, check a small set against amendment histories and compare OGS capital payments at the transaction level. The year is the starting April year. Annual files can be large and contain sensitive public records.

```sh
python3 -m nyfi state-ledger --year 2023
python3 -m nyfi state-find --ledger LEDGER --repeat
python3 -m nyfi state-match --ledger LEDGER --sample
python3 -m nyfi state-ogs --ledger LEDGER
```

Replace `LEDGER` with the first command's capture ID. The last two commands contact public sources. Reports stay in `private/`. These checks have separate coverage from the public authority and city workflows.

Use the [reconciliation guide](docs/reconciliation.md) to compare notices to NYC contract registrations, reconcile spending by financial document ID and check earlier state filings. You can also attach a public source with its acquisition receipt and a page-specific observation. Refresh the offline board with `python3 -m nyfi report` and select **With checks**. The original leads stay available for comparison.

## Corroborate project context

The [OGS project guide](docs/projects.md) adds construction awards, emergency awards and listed active consultant contracts. Compare these bounded registers against saved state contract histories, retain unresolved party and date questions, and cite exact project or capital payment fields in a private evidence review.

```sh
python3 -m nyfi project-capture --source active-consultants
python3 -m nyfi project-crossref --register REGISTER --histories HISTORY
```

Number conventions generate provisional candidates. A current listing or agreeing label cannot establish historical eligibility, invoice authorization or fraud. All outputs stay under `private/projects/`.

## Compare oversight records

Use the [oversight guide](docs/oversight.md) to capture OGS responsibility determinations, the DOL debarment list and selected OSC audits. Compare names and dates against saved state payments, preserve audit follow-ups and search PDF page text locally. Reports explain identity and coverage gaps. Capture and comparison are separate commands.

```sh
python3 -m nyfi oversight-registry
python3 -m nyfi oversight-match --registry SNAPSHOT --ledger LEDGER
python3 -m nyfi audit-index
python3 -m nyfi audit-capture --urls-file private/audit-urls.txt
```

## Add county audits and review evidence

Use the [county and evidence guide](docs/county-evidence.md) to collect OSC county-related audits and Erie County-issued reports, search retained PDF pages and cross-reference saved state contract histories. A private claim can link exact passages or payment lines, record contrary evidence and track identity, time, directness and independence assessments.

```sh
python3 -m nyfi county-index --source osc --pages 2
python3 -m nyfi county-index --source erie
python3 -m nyfi claim-create --record-file private/claim.json
```

Reports show source hashes, page locators, acquisition questions and review gaps. Checkpoints preserve review history for later verification. Every new record stays in `private/`.

## Optional local model

`discover` saves catalog metadata and ranks candidates by the presence of party, money, identifier and time fields. These hints are imperfect. Verify who published a dataset, what a row represents and whether it can be used for the proposed purpose.

For a local server implementing OpenAI-compatible chat completions, supply a model ID and port. Use a locally served model with external forwarding disabled.

```sh
python3 -m nyfi tag --model MODEL_ID --port 8080 --top 3
```

Alternatively save `{"port": 8080, "model": "MODEL_ID"}` in **`private/model.json`** and run `python3 -m nyfi tag`. Use `--catalog CATALOG_ID` to select an earlier search. The client posts only the public catalog title, a bounded description and field hints to loopback. It accepts one of six tags, caches valid replies and writes suggestions separately. It has no tools and cannot fetch model-proposed links. The review rules, case notes and packets never call the model.

## Connect a local agent

Run the included [read-only MCP server](docs/mcp.md) over stdio. The `nyfi-mcp` launcher exposes four tools for listing, verifying, searching and inspecting saved runs. By default the agent can see only the synthetic demo through these tools. Start with `--live` to read real captures in a trusted local client. Add `--state` for saved state payments, `--oversight` for audit and responsibility context or `--research` for county excerpts and quoted claim evidence. Each flag enables three additional tools.

## Keep the public repository clean

The MIT license covers the software. Source records remain subject to their publishers' terms. Keep all real data, local settings, research, drafts and generated outputs under the ignored **`private/`** directory. Treat the whole directory as sensitive. It is local plaintext. Use encrypted storage and backups. Never upload it in a bug report.

The [privacy checklist](docs/privacy.md) covers commit identities, publication guards and checks before pushing. Use [private security reporting](SECURITY.md) for software vulnerabilities. Public issues are for synthetic software examples only.

## Work on the software

Start with the [contribution guide](CONTRIBUTING.md). The [development guide](docs/development.md) maps the modules and coding conventions. Run offline tests with `python3 -m unittest discover -s tests -v`. After committing, use `python3 check-release` to inspect and test a disposable archive of HEAD with Python and Git. Working-tree changes are excluded from the snapshot.

An optional, manually triggered GitHub workflow uses synthetic records on Python 3.11 and 3.14 with read-only permissions and no uploaded artifacts. It has no push, pull-request or scheduled triggers. Local release checks work independently of GitHub Actions availability. No private workspace or model configuration is needed.

See the [iteration plan](docs/roadmap.md) for the next research experiments and [agent instructions](AGENTS.md) for working in a shared checkout.
