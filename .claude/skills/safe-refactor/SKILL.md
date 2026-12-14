---
name: safe-refactor
description: Use when splitting a large file or extracting components/modules in CrowdSight, such as App.tsx or the 600-740 line feature components and routers. Covers characterization tests first, behaviour-preserving moves, and one-component-per-commit discipline.
---

# Safe refactor

> **Ask the maintainer before starting.** Any refactor over ~300 changed lines in one file needs approval. `docs/ai/REFACTOR_PLAN.md` is a plan, not a mandate — it is not approved for execution by default.

Current large files: `web/src/App.tsx` (1618), `ExecutiveReportModal.tsx` (737), `NewSessionWizard.tsx` (734), `routers/analytics.py` (724), `ZoneEditor.tsx` (719), `ReviewWorkspace.tsx` (615), `SessionLibrary.tsx` (551). (`web/src/contracts/api.ts` is generated — never refactor it.)

## The rule

**A refactor changes structure, never behaviour.** If a test had to change to make a refactor pass, it was not a refactor. Stop and separate the two.

## Order of operations

1. **Characterize first.** Before moving anything, add tests that pin current observable behaviour — rendered output, API calls, state transitions, error/unavailable states. If coverage of the target is thin, this step *is* the work.
   ```bash
   bash scripts/ai/verify.sh --full      # record green baseline + coverage number
   ```
2. **Extract one unit.** Move a component/function to a new file. Re-export from the original path so imports keep working.
3. **Run the same tests, unchanged.** Green with zero test edits = behaviour preserved.
4. **Commit.** One component or module per commit, conventional message (`refactor: extract ZoneCanvas from ZoneEditor`).
5. **Repeat.** Update call sites and drop the temporary re-export only in a final, separate commit.

## Keep behaviour identical

- Don't change props, public function signatures, or exported names in the same commit as a move.
- Don't "fix" a bug you find mid-refactor — note it in `docs/ai/FINDINGS.md` and fix it in its own commit with its own failing test.
- Don't reformat, reorder imports beyond what ruff/tsc require, or rename variables while moving.
- Preserve hook order and effect dependencies exactly in React extractions — reordering hooks changes behaviour.
- Keep EN+VI strings together when copy moves; semantic lint must stay green.

## Frontend specifics

- Target shape: `web/src/features/<feature>/` with `<Feature>.tsx`, child components, `use<Feature>.ts` hooks, and tests beside them.
- Prefer extracting **presentational** children first (they take props and are easy to test), then hooks/state, then routing last.
- `App.tsx` is the highest-risk file: extract route-level views one at a time; routing/history behaviour is covered by `App.test.tsx` (including popstate) — that test must pass untouched.
- Keep the `@/` alias; don't introduce deep relative chains.

## Backend specifics

- `routers/analytics.py`: split by resource into sibling modules, keep the same `APIRouter` prefixes and operation IDs.
- **Route paths, status codes, and response models must not move.** Verify with the snapshot:
  ```bash
  make openapi && git diff --exit-code contracts/app-v1/openapi.json
  ```
  A nonempty diff means you changed the contract — revert or ask.
- mypy strict must stay at 0 errors.

## Done when

- [ ] Tests pass **without having been modified**.
- [ ] `contracts/app-v1/openapi.json` is byte-identical (backend) / `pnpm run check` green (frontend).
- [ ] Coverage did not drop.
- [ ] Each commit moves one unit and is independently green.
