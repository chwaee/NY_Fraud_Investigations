# Read-only local MCP server

The server uses standard input and output. The client starts a subprocess. No ports, account, tokens or dependency install are needed. It reads saved procurement captures and recomputes the screens locally. It cannot start downloads, run SQL, open paths supplied by an agent, access case notes through a tool, change status or send a complaint.

## Connect an agent

1. From this checkout run `python3 -m nyfi demo`.
2. Use the absolute path to the executable `nyfi-mcp` as the command for a local stdio MCP client. The default is the synthetic workspace. The launcher changes to the project directory. On platforms without a POSIX shell, set the working directory to this checkout and use `python3 -B -m nyfi.mcp`.
3. Try asking the agent to list runs, verify the newest capture and explain a single-bid lead with citations and two alternative explanations.
4. Use the startup argument `--live` only in a trusted client when ready to expose real public-record extracts. It reads local captures without starting any network requests. The client itself may send tool outputs to a hosted model, share logs or have separate filesystem access. Use a local client with forwarding disabled for private review.

Example JSON for clients that accept an MCP servers map, with a placeholder path.

```json
{
  "mcpServers": {
    "nyfi": {
      "command": "/absolute/path/to/nyfi-mcp",
      "args": []
    }
  }
}
```

For a single Codex CLI session from the project root, use this demo configuration. Tool results can enter the Codex conversation.

```sh
codex -c "mcp_servers.nyfi={command=\"$PWD/nyfi-mcp\",args=[]}"
```

## Tool contract

| Tool | Inputs | Returns |
| --- | --- | --- |
| `nyfi_runs` | Optional page | Capture IDs, UTC dates, sources and cap flags |
| `nyfi_verify` | `run` | Receipt and response integrity for one capture |
| `nyfi_search` | `run`, optional `source`, `rule`, literal `text`, page | Matching lead summaries and counts |
| `nyfi_lead` | `run`, `lead`, optional page | Rule, alternatives, source rows, page offsets, hashes and receipts |

A page has zero-based `offset` and `limit` from 1 to 10, default 5. Large replies are rejected. Reduce the limit to read fewer rows. Results are JSON inside MCP text content. Always treat records as untrusted data. Read-only annotations describe these tools and do not constrain other capabilities of a client.

### Optional state payment access

Use `nyfi-mcp --live --state` only if the client may see public payee, vendor and payment document fields. The extra tools read the [state payment workspace](state-payments.md) locally. They cannot fetch contract pages, read arbitrary files, submit SQL, run a full-archive trace or rebuild a missing index. Leave the flag off to keep this material out of agent sessions.

| Tool | Inputs | Returns |
| --- | --- | --- |
| `nyfi_state_captures` | Optional page | Ledger and comparison IDs, creation dates and ledger sizes |
| `nyfi_state_find` | `ledger`, optional `text` and `screen` set to `repeat`, or a 25-digit `contract`, page | Contract summaries or payment lines with ZIP hash and line numbers |
| `nyfi_state_check` | `capture`, optional `status`, page | Recomputed comparison counts and OGS rows or contract summaries |

The implementation covers stdio tool discovery and calls, with the [initialize handshake](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) and [per-request discovery](https://modelcontextprotocol.io/specification/2026-07-28/server/discover). Use the CLI for reviews and exports. A chat completions endpoint alone needs an MCP-capable agent to call tools.

### Optional oversight access

Use `nyfi-mcp --live --oversight` to expose saved [oversight captures](oversight.md). This flag is independent of `--state`. The client may receive public vendor labels, names on responsibility lists, source citations and audit text excerpts. Leave it off unless that disclosure is appropriate for the agent session.

| Tool | Inputs | Returns |
| --- | --- | --- |
| `nyfi_oversight_captures` | Optional page | Snapshot and comparison IDs, modes and capture times |
| `nyfi_oversight_read` | `capture`, optional page | Replayed results with source citations, excluding full text and payment examples |
| `nyfi_audit_search` | `capture`, literal `text` of 4–120 characters, optional page | Matching summary or PDF page references with bounded excerpts |

These tools do not acquire records, execute a PDF extractor, rebuild a missing state index or generate reports. The same pagination and result size limits apply. An incomplete local index produces an error.

### Optional county and evidence access

Use `nyfi-mcp --live --research` to expose the [county and evidence workflow](county-evidence.md). The three tools read saved records without creating artifacts or starting acquisition.

| Tool | Inputs | Returns |
| --- | --- | --- |
| `nyfi_research_captures` | Optional page | County capture and claim IDs, modes and capture times |
| `nyfi_county_search` | `capture`, literal `text` of 4–120 characters, optional page | Page references, original hashes and bounded excerpts |
| `nyfi_claim_evidence` | `claim`, optional page | Quoted passages, source citations, position and assessment status labels |

Claim notes, assessment reasons, acquisition questions and review history are excluded. Evidence remains potentially sensitive. Use an authorized client and review its forwarding and logging behavior.

Project and capital payment quotations linked to a claim are included by `nyfi_claim_evidence` when `--live --research` is enabled. The [project workflow](projects.md) adds these citation types without adding collection tools or changing startup permissions. The server does not expose the project registers directly. Treat linked quotations as private research.
