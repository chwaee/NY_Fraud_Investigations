# Working on the software

Run commands from the checkout root using Python 3.11 or newer. The application and test suite use the standard library. Keep real records, configuration, diagnostics and generated views under the ignored `private/` directory. See the [privacy checklist](privacy.md) before preparing public changes.

## Code map

| Area | Modules |
| --- | --- |
| Command definitions and dispatch | `__main__.py` groups argument definitions and handlers by workflow. Demo restrictions are checked before dispatch. |
| Retained objects and receipts | `store.py` provides atomic writes, content hashes and capture identity checks. |
| Procurement and payments | `sources.py`, `rules.py`, `checks.py`, `state_ledger.py` and `state_checks.py` keep collection and replay explicit. |
| Oversight and county sources | `oversight_sources.py`, `oversight.py` and `county.py` retain source-specific layout and provenance checks. |
| OGS project registers | `projects.py` retains bounded award and consultant listings, with separate provisional history comparisons. `project_report.py` renders context and coverage limits. |
| Evidence reviews | `evidence.py` resolves exact citations and preserves append-only events and checkpoints. |
| Workspace inventory and search | `workbench.py` assembles verified capture metadata, extraction coverage and literal search results. |
| Shared HTML | `html_report.py` owns escaping, accessible tables, navigation, date display and the script-free page shell. It loads no collection or payment modules. |
| Report views | The `*_report.py` modules render their workflow's data. `workbench_report.py` composes inventory and search sections. |
| Local agent interface | `mcp.py` exposes bounded read-only tools behind the existing startup permissions. |

## Readable changes

Use descriptive names and direct control flow. Keep argument handling, source verification and HTML assembly in their respective modules. Extract a function when it gives a coherent operation a useful name. Preserve source-specific distinctions when sharing code.

Keep comments focused on non-obvious constraints, including privacy boundaries, replay integrity, ambiguous identifiers, matching cardinality and extraction page numbering. Names and short functions should explain routine steps. A concise module or function docstring can describe a meaningful contract.

Refactoring should preserve CLI flags, input validation, data schemas, evidence locators and historical replay. Changes to screening semantics follow the versioning guidance in the [field guide](field-guide.md). Use synthetic fixtures for public regression tests. Keep before-and-after checks of actual retained material private.

## Validate a change

```sh
python3 -m unittest discover -s tests -v
python3 -m nyfi demo
python3 -m nyfi --demo verify
```

For authorized work with real records, run `python3 -m nyfi verify` separately. A refactor can also compare workbench output and search results before and after, accounting for generation timestamps and software versions. Preserve original receipts and review events during this comparison.

After committing reviewed public files, run `python3 check-release`. It validates the committed tree against the public-file policy, safely extracts a disposable archive using the Python standard library and runs the synthetic suite, demo and demo verification. It ignores uncommitted changes and inherited Python import settings. No separate tar command is needed.

Repository tests also check Python 3.11 syntax and local Markdown links. The optional GitHub workflow tests Python 3.11 and 3.14 with pinned actions and read-only repository permissions. Start it manually from the Actions tab when hosted runners are available. It has no push, pull-request or scheduled triggers, investigation inputs or artifact uploads. Local release checks remain usable when hosted validation is unavailable. Review action updates against the upstream releases and [GitHub's workflow security guidance](https://docs.github.com/en/actions/reference/security/secure-use).

Inspect the staged patch, commit identity and outgoing history with the privacy hooks active before publication. See [CONTRIBUTING.md](../CONTRIBUTING.md) for safe bug reports and [SECURITY.md](../SECURITY.md) for vulnerability reporting.
