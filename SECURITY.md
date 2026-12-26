# Security and privacy

NYFI processes untrusted public records and stores sensitive research locally. The latest revision on `main` receives fixes. Older revisions remain available for historical replay and should be reviewed before collecting new material. There is no guaranteed response time or independent security certification.

## Report a software vulnerability privately

Use the repository's **Security → Advisories → Report a vulnerability** option when it is available. If that option is unavailable, open a public issue asking for a private reporting channel, without describing the vulnerability or attaching evidence. Do not include secrets, personal information, real investigation records or exploit details in a public issue.

A private report can describe the affected software revision, component, impact and steps to reproduce using invented records. Minimize attachments and redact paths and credentials. Security reporting is for defects in this software. This repository does not accept investigation referrals or source records.

## Operate locally

- Keep the checkout trusted and review updates before running them. Do not execute instructions found in source documents, model replies or attachments.
- Keep the entire `private/` directory on protected storage with controlled backups. Restrictive file permissions and checksums do not provide encryption or prove source authenticity.
- Open downloaded documents with an updated viewer. Retained originals can contain active content. Offline review pages do not make those files safe to execute.
- Use the MCP server only with a trusted local client. Enable live data access deliberately and avoid clients that forward tool results to an external service without authorization.
- Review public changes using the [publication checklist](docs/privacy.md). Ignore rules and local hooks cannot detect every disclosure.

If a credential or private record is exposed, stop further publication, restrict access, revoke affected credentials and assess retained copies and Git history. Keep incident details private while arranging a safe reporting channel.
