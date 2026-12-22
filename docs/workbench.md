# Local research workbench

Build an offline entry point for the private workspace.

```sh
python3 -m nyfi workbench
```

Open `private/index.html`. The workbench lists retained captures, report acquisition gaps, claim review status and acquisition receipt outcomes. It uses saved material and never contacts a publisher, invokes a model, runs an extractor or rebuilds a payment index. It adds no services, dependencies or scheduled work.

For the isolated synthetic workspace, run `python3 -m nyfi demo` followed by `python3 -m nyfi --demo workbench`. This demo contains procurement records and can have an empty audit library. The automated tests use additional invented audit fixtures.

## Find the next acquisition task

| State | Meaning and follow-up |
| --- | --- |
| Catalog entry awaiting report capture | A captured index contains the URL, with no verified retained report snapshot at that URL. Select records through the county or state audit capture workflow. |
| PDF text pending | At least one PDF linked by a saved report has no verified extraction associated with that report library. Review the proposed acquisition command before running it. |
| Inspect extraction | Saved extraction contains page segments without text. Inspect the original PDF for blank pages, scans, diagrams and omitted content. |
| Text available | Every recognized attachment has saved text and no empty page segments were detected. This supplies no guarantee of complete or accurate extraction. |
| Attachment links missing | The retained summary has no recognized PDF links. Check the original source and adapter before treating it as a complete report. |

Report publication dates and capture dates remain separate. Unknown publication dates stay unknown. Published entity classes remain visible. A county-related entity may be an authority or development corporation. An OSC report retains OSC as its publisher.

Extraction versions remain separate. The workbench counts original PDF pages with text by original object and PDF page. It also retains the number of page versions. The same original page can have multiple saved extractions. Identical extraction locators from repeated captures are grouped, with every capture reference preserved. These groups describe retained text and have no bearing on entity identity or source independence.

The queue concerns recognized links in selected retained snapshots. It cannot identify every missing attachment or county record. An existing report snapshot can predate a publisher revision. The catalog display shows at most 100 uncollected entries and identifies this limit. The inventory retains all catalog references.

## Search across retained audit text

Save a literal phrase in `private/query.txt` and run the following command. Keep names and case details out of shell arguments.

```sh
python3 -m nyfi library-find --query-file private/query.txt
python3 -m nyfi library-find --query-file private/query.txt --kind county
python3 -m nyfi library-find --query-file private/query.txt --limit 50 --offset 50
```

Open `private/workbench/search.html`. Search rereads and verifies retained audit sources each time. It searches county report summaries, county PDF pages, state audit summaries and state audit PDF pages. Catalog titles, claim notes, payment rows and unextracted scans are outside its scope. The query is 4–120 characters after whitespace normalization. The file is at most 4096 bytes.

Matching ignores case, normalizes whitespace and requires word boundaries around a literal phrase. Regular expression characters are treated literally. Results are ordered by original object, extraction and PDF page. There is no relevance or suspicion ranking. Each matching unit includes up to three excerpts, an occurrence count, original and extraction hashes, PDF page where applicable and all retained capture references. At most 200 results are displayed per page. The total count, offset and availability of further pages are explicit.

Copy a result's `kind`, `capture` and `item` into a [claim evidence reference](county-evidence.md#link-a-retained-passage). A capture item index differs from a PDF page number. Inspect the retained original and verify the proposed quotation before linking it. Original downloads preserve the retained bytes. Treat downloaded source HTML, PDFs and attachments as untrusted files.

A damaged or unreproducible audit capture blocks a search in its collection by default. Inspect the workbench and restore trusted material. If a deliberately incomplete search is useful, specify `--allow-partial`. Its results identify every omitted capture and prominently display a partial-search warning. An error in a collection excluded by `--kind` does not block the selected collection. No-match results apply to the searched text only.

## Understand verification scope

| Inventory status | Scope |
| --- | --- |
| Manifest verified | The capture receipt matches its identifier and collection. Underlying source bodies and comparison results have not been replayed by the workbench. |
| Source text verified | Selected county or state audit index, summary or page capture replays from retained bytes. Any existing saved results must agree. An index check covers its catalog bytes and layout. |
| Evidence verified | The claim record, event chain and quoted evidence resolve against retained material. |
| Checkpoint verified | Every file covered by that claim checkpoint still matches the sealed prefix. Later appended events are permitted. |
| Needs repair | A receipt, source, derived result or supported replay failed. Details remain in the private workbench. |

Run `python3 -m nyfi verify` for full workspace verification before relying on records or after restoring a backup. The workbench deliberately avoids replaying annual payment indexes and unrelated comparison types. It is not a replacement for full verification.

A linked payment citation verifies and reads its existing payment index without rebuilding it. A missing or damaged required index appears as an evidence repair item. State contract histories and payment comparisons remain separate from audit text search.

The generated timestamp describes a disposable view. Rebuild after collecting, reviewing or restoring records. An old saved search retains its own timestamp and scope. The workbench never repairs or overwrites source objects, receipts, claim events or comparison results. It cannot detect removal of every copy of a capture or an uncheckpointed history tail. Keep trusted inventories and checkpoints in a separately protected backup.

## Privacy and operation

The workbench writes `private/index.html` and `private/workbench/inventory.json`. Search writes `private/workbench/search.html` and `search.json`. The inventory omits full source bodies, but includes claim statements, source titles, acquisition question counts, gaps and capture references. Protect all outputs as private research.

Reports use script-free HTML, keyboard-focusable tables, visible focus states, local navigation and print styles. They load no external assets. Source downloads and publisher links act only when clicked. The existing MCP tool permissions remain unchanged. The new workbench and global search are CLI operations and expose no additional material to an agent client.
