@AGENTS.md

## Claude-specific notes

Everything project-related lives in `AGENTS.md` above. This file only lists the Claude Code extras.

### Skills (`.claude/skills/`)

Invoked automatically by their trigger description; you can also ask for one by name.

| Skill | Trigger |
|---|---|
| `crowdsight-verify` | Before claiming any work is done or passing. |
| `api-contract-change` | Adding/changing a FastAPI route or response model. |
| `observation-contract` | Touching the v1 schema, fixtures, `validator.py`, `aggregation.py`, `freshness.py`. |
| `backend-testing` | Writing Python tests. |
| `frontend-testing` | Writing Vitest/RTL tests. |
| `domain-language` | Writing UI copy, docs, reports or labels. |
| `safe-refactor` | Splitting large files. |

### Subagents (`.claude/agents/`)

Run the read-only reviewers **in parallel**; give writer agents narrow file scopes so they don't collide.

| Subagent | Scope |
|---|---|
| `codebase-auditor` | Read-only baseline, dead code, dependency drift. Reports only. |
| `backend-test-writer` | Python coverage. Edits `tests/**` only. |
| `frontend-test-writer` | Vitest coverage. Edits `web/src/**/*.test.ts(x)` + test utils only. |
| `bug-fixer` | One confirmed finding: reproduce -> root cause -> minimal fix -> regression test. |
| `security-reviewer` | Read-only: auth/JWT, RBAC, path traversal, secrets, CORS, upload limits. |
| `contract-guardian` | Read-only: schema/fixtures/OpenAPI snapshot/TS client stay in sync. |
| `domain-semantics-reviewer` | Read-only: flags forbidden count claims (a count is not occupancy, not attendance, not capacity, not density), zero-for-unknown, heat-map wording. |
| `refactor-planner` | Read-only, produces a plan only. |
| `code-reviewer` | Fresh context, reviews `git diff main...HEAD` against AGENTS.md. |

### Hooks (`.claude/settings.json`)

Enforced automatically — do not try to work around them:

- **PreToolUse Edit/Write/MultiEdit** -> `guard_paths.py` blocks writes to `.env*`, weights, video, `openapi.json`, `pnpm-lock.yaml`, `supabase_seeds/**`, `requirements/*.lock.txt`.
- **PreToolUse Bash** -> `guard_bash.py` blocks force-push, `rm -rf` outside temp, Supabase loaders, `supabase.co`, and `git add` of forbidden extensions.
- **PostToolUse Edit/Write** -> `post_edit.py` runs `ruff check --fix` on `.py` and the semantic linter on `.py/.ts/.tsx/.md/.json`.
- **Stop** -> `stop_verify.py` runs the fast check; a failure sends you back to fix it.
- **SessionStart** -> prints branch, `git status -sb`, and points at `docs/ai/BASELINE.md`.

Personal overrides belong in `.claude/settings.local.json` (gitignored).

### Working agreement

- Reproduce before you fix: failing test first, then the fix (TDD).
- Stop and ask before: schema/contract shape changes, deleting files, refactors over ~300 changed lines in one file, adding a production dependency, or changing CI gates.
- Back every "fixed"/"passing" claim with actual command output.
