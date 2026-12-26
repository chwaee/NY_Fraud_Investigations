# OGS project registers and contract context

Project adapter revision 1 retains three public registers linked from the [OGS Design & Construction resource page](https://ogs.ny.gov/design-construction).

| Source option | Published material | Coverage limit |
| --- | --- | --- |
| `construction-awards` | [Construction contract awards](https://online2.ogs.ny.gov/dnc/contractorConsultant/esb/ESBContracts.asp) | Rolling window printed on the source page. |
| `emergency-awards` | [Emergency contract awards](https://online2.ogs.ny.gov/dnc/contractorConsultant/esb/ESBEmergencyContracts.asp) | Rolling window printed on the source page. |
| `active-consultants` | [Listed active consultant contracts](https://online2.ogs.ny.gov/dnc/contractorConsultant/esb/esbConsultantOpsActive.asp) | Current listing, with publisher-supplied award and expiry dates. |

A register supplies project context. It cannot establish that an invoice was authorized, work was delivered, an entity remained eligible or fraud occurred. Award amounts are obligations. Do not treat them as payments or losses. These registers and the capital payment dataset share OGS as publisher and may share underlying systems.

## Capture and replay

```sh
python3 -m nyfi project-capture --source construction-awards
python3 -m nyfi project-capture --source emergency-awards
python3 -m nyfi project-capture --source active-consultants
python3 -m nyfi project-replay CAPTURE
```

Each collection contacts exactly one approved HTTPS endpoint, without names or case details in the request. It requires no credentials or paid service. Redirects and denied access are not bypassed. HTTP errors retain a bounded response excerpt. Successful but unrecognized responses remain held with their original bytes and receipts. A held capture supplies no accepted project evidence.

The parser requires one recognized table, complete fields, supported dates and at most 2,000 nonblank data rows within a three-megabyte response. Award rows must fall within the source's printed window. Repeated rows, ambiguous tables and empty results require review. Blank formatting rows are skipped while preserving one-based source-table row positions, including the header.

The original HTML, URL, response headers, UTC retrieval time, size and SHA-256 remain private. Legacy pages that fail UTF-8 decoding can be decoded strictly as Windows-1252. The chosen decoder is recorded in replay results. Original bytes remain unchanged. An accepted layout does not authenticate the publisher's assertions.

Open `private/projects/CAPTURE/review.html`. The report links its receipt and complete JSON fields. Replay is offline. The [workbench](workbench.md) lists these captures separately. Its global audit search excludes project registers.

An existing locally retained receipt can be imported with `--receipt private/receipt.json`. Its URL, size and object hash must agree with the selected source. The referenced original must already exist under `private/objects/`. Import validation checks consistency and cannot authenticate an outside acquisition receipt.

## Compare retained histories

```sh
python3 -m nyfi project-crossref --register REGISTER --histories HISTORY_A HISTORY_B
```

Choose one retained register and one to twelve distinct [state contract history captures](state-payments.md#compare-contract-histories). Payment comparisons cannot serve as contract histories. The command does no acquisition, inference, index creation or payment assignment.

The initial number conventions generate candidates only. A consultant code such as invented `SF123` proposes OSC short number `D0SF123`. An invented construction code `12345-C` proposes `D12345C`, and emergency code `EF123-G` proposes `DEF123G`. Other formats produce no candidate. These transformations are hypotheses about publication formats. They never generate a full state contract ID or establish a common legal entity.

A unique number candidate receives `context_agrees` only when the complete vendor labels agree after case, whitespace and punctuation normalization, the OSC agency label is OGS and the retained history already has an aligned result. All words and legal suffixes remain significant. Multiple candidates, party differences, agency differences and held histories remain separate outcomes. No fuzzy matching or entity merging occurs.

The report preserves OGS award and expiry dates alongside OSC approval and effective-start dates. These dates describe different events and need not agree. A current active listing cannot prove historical eligibility. Expired terms may remain listed. A missing number covers only the selected register and its publication window. It cannot clear a subject or establish that an older contract did not exist.

## Cite project and capital payment rows

The [evidence workflow](county-evidence.md#link-a-retained-passage) accepts a project register reference using `{"kind":"project","capture":"CAPTURE_ID","item":0}`. Item indices are zero-based. The citation also pins the one-based source-table row, original hash, publisher and retrieval time. Quotations are checked against the JSON serialization of the retained table fields. Quotations refer to parsed field values and retain the original HTML hash.

A retained OGS payment comparison row can be cited using `{"kind":"capital_payment","capture":"CHECK_ID","item":0}`. Its source fields and publisher row ID are pinned to the original JSON response. The cited entry records the published amount and quarter. It does not prove disbursement, explain an adjustment or authorize an invoice.

Use `context`, `supports` and `contradicts` narrowly for a specific factual statement. Preserve contrary evidence and acquisition gaps. Agent assessments remain drafts. Project registers and OGS payment data share a publisher. Agreement across them cannot establish independent observations. Publisher and source-family counts remain descriptive.

Run `python3 -m nyfi verify` after collection, evidence changes and restoration. Verification checks originals, accepted parsers and any saved derived results. Existing screening, state matching, oversight and evidence interpretations remain unchanged.
