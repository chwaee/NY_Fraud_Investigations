# Contributing to NYFI

NYFI is a local research tool for reviewing New York public records. Improvements should preserve provenance, explain uncertainty and keep human decisions separate from automated suggestions.

## Get started

Use Python 3.11 or newer with SQLite support and Git. Clone the repository and run commands from its root. The software and tests need no third-party Python packages.

```sh
python3 -m nyfi demo
python3 -m unittest discover -s tests -v
python3 -m nyfi --demo verify
```

The demo contains invented records. Generated files stay under `private/`. Read the [development guide](docs/development.md) for the module map and coding conventions, and the [field guide](docs/field-guide.md) before changing analysis or collection.

## Propose a focused change

A software bug report should include the Python version, command with invented arguments, expected behavior, actual behavior and a minimal synthetic example. For a source adapter, describe the official publisher, access conditions, row meaning, coverage, stable identifiers and expected limits. Keep discovery and approved acquisition separate.

Public issues and pull requests must contain software information only. Do not upload your private workspace, real excerpts, capture IDs, screenshots, configuration, model logs or allegations about a subject. Check tracebacks and filenames for identifying details. Report security concerns using [SECURITY.md](SECURITY.md).

Keep changes small enough to review. Use descriptive names and comments for important constraints. Include boundary tests and ordinary explanations for discrepancies. A screening change also needs a rule revision, field guide update and updated synthetic example. Preserve historical replay and never silently merge entities.

## Validate and review

Run the three commands above before submitting a change. After committing, run `python3 check-release` to validate the committed snapshot without your private workspace. See the [privacy checklist](docs/privacy.md) for staged-file and history review. The included hooks support the project's single-maintainer publication process. Other contributors can review their applicability before enabling them.

The optional GitHub workflow can be started manually from the Actions tab when hosted runners are available. It checks the public committed tree with synthetic records on Python 3.11 and 3.14. Pushes and pull requests do not trigger hosted jobs. These checks do not validate an investigation, source freshness or a contributor's private workspace. Real-workspace verification is a separate local step requiring access and authorization.

Contributions are provided under the repository's [MIT license](LICENSE). Publishers' records retain their own terms and restrictions.
