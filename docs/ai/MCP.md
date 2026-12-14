# MCP servers

Project-scope servers live in [`.mcp.json`](../../.mcp.json). Secrets are referenced **only** as `${ENV_VAR}` and never committed. Package names and flags were verified against the registry on 2026-12-14.

## Enabled

| Server | Package | Purpose |
|---|---|---|
| `playwright` | `@playwright/mcp` (0.0.87) | Drive the Vite UI for end-to-end checks of the wizard, player, zone editor, and role-based views. Replaces the ad-hoc `scripts/test_browser_roles.js`. |
| `context7` | `@upstash/context7-mcp` (4.9.9) | Current docs for FastAPI, pydantic v2, SQLAlchemy 2, React Query v5, Vitest. |
| `github` | `ghcr.io/github/github-mcp-server` | Read CI runs and logs; open issues and the PR. |

### Required environment variables

```bash
export CONTEXT7_API_KEY=...              # context7 (free tier works)
export GITHUB_PERSONAL_ACCESS_TOKEN=...  # github; scope: repo + read:org
```

Unset variables simply leave that server unavailable; nothing else breaks.

### Notes on package choices

- The official `@modelcontextprotocol/server-github` npm package is **archived and unmaintained** ("no security guarantees"), so `.mcp.json` uses GitHub's current container image instead. If Docker is unavailable, the `gh` CLI covers the same ground: `gh run list`, `gh run view --log-failed`, `gh pr create`.
- Playwright MCP needs a browser on first use: `npx playwright install chromium`.

## Disabled by default: read-only Postgres

**Not** in `.mcp.json` on purpose. CrowdSight's rules forbid running against a real `DATABASE_URL` or any Supabase project, and tests use SQLite in a temp dir. Enable it only for a **local or dev** database, and only read-only.

To enable, copy this into `.claude/settings.local.json` (gitignored) or add it to a local, uncommitted `.mcp.json`:

```json
{
  "mcpServers": {
    "postgres-readonly": {
      "command": "npx",
      "args": ["-y", "@henkey/postgres-mcp-server", "--connection-string", "${LOCAL_DATABASE_URL}"],
      "env": { "LOCAL_DATABASE_URL": "${LOCAL_DATABASE_URL}" }
    }
  }
}
```

Rules if you turn it on:

- `LOCAL_DATABASE_URL` must point at `localhost` or a disposable dev database — **never** production and never `*.supabase.co`.
- Connect with a role that has `SELECT`-only grants; do not rely on the client to stay read-only.
- `@modelcontextprotocol/server-postgres` (the obvious choice) is also **archived/deprecated**; `@henkey/postgres-mcp-server` is a maintained alternative.

## Verifying

```bash
claude mcp list     # shows configured servers and connection status
```

A server that fails to start is non-fatal: the rest of the toolchain, and all of `scripts/ai/verify.sh`, work without any MCP server.
