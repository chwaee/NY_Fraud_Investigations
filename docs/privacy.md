# Public code and private research

## Separate the two at collection time

Run from a trusted checkout. Keep the ignored `private/` directory on encrypted storage with restricted backups. The CLI uses a restrictive file creation mask on Unix. It does not encrypt files or repair permissions on existing directories. Review browser history, sync, extensions, editor backups, shell history, AI transcripts and local model logs. Avoid names and sensitive details in shell arguments.

Search terms and data queries go to their respective public endpoints. No case log is sent by those commands. A local model server can forward traffic if configured to do so. Verify its settings. Never pass a real case to an external model without a specific disclosure review. For local agent access see [MCP setup](mcp.md).

## Publication checklist

1. Keep all personal notes, private paths, system and model settings, actual leads, source responses and screenshots out of the public tree. Use only invented examples in tests. Do not submit real cases through public issues or pull requests.
2. Review the hooks before enabling them in a new checkout. The included hooks implement a strict single-maintainer release workflow. They require a project pseudonym, allow only the main branch for pushes, inspect outgoing snapshots and messages, reject signatures and unreviewed commit metadata, and block common secrets, emails, home paths and unapproved file types. They are optional for other contributors. They intentionally block alternate identities and merge histories until reviewed.
3. For the project release identity and guards, run these commands only in the intended local checkout.

```sh
git config --local user.name "NYFI Contributors"
git config --local user.email "contributors""@nyfi.invalid"
git config --local commit.gpgSign false
git config --local core.hooksPath .githooks
```

4. Stage individual reviewed files by name. Inspect `git diff --cached --name-status`, `git diff --cached`, `git diff --cached --check` and author and committer identities. Use UTC for release commits. Review the entire outgoing history before a push. The public host will still identify the repository owner and may show account activity.
5. The release checker also inspects the committed public tree, without requiring a release identity. The ignore rules and pattern checks cannot recognize every identifying detail. They are local safeguards and are not enforced by the host. Never bypass them to publish an investigation. If information is exposed, stop publishing, restrict access, revoke affected secrets and assess copies and history with the host. Deleting the latest copy alone leaves prior commits intact.

Store the private research separately when moving machines. A clone contains only the software. Test the restore with `python3 -m nyfi verify`. Treat IDs and unencrypted backups as sensitive.

The workbench and global text search also produce private research. Keep `private/index.html` and `private/workbench/` local with the rest of the workspace. They contain source titles, claim statements, capture identifiers, excerpts and diagnostic details. Do not attach their HTML or JSON files to public issues.
