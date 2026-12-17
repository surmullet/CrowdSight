# web/AGENTS.md — CrowdSight frontend

Inherits everything in the root [`AGENTS.md`](../AGENTS.md). Frontend specifics only.

## Stack

React 18 + Vite 6 + TypeScript (strict) + Tailwind 3 + Zustand 5 + React Query 5. Tests: Vitest 3 + Testing Library + jsdom. Package manager: pnpm, version pinned by `packageManager` in `package.json`.

## Commands

```bash
pnpm install --frozen-lockfile   # never plain `pnpm install` in CI
pnpm dev                         # :3000, proxies /api -> 127.0.0.1:8001
pnpm run check                   # tsc --noEmit && vitest run   <- the gate
pnpm test                        # vitest run
pnpm typecheck                   # tsc --noEmit
pnpm codegen:api                 # regenerate src/contracts/api.ts from ../contracts/app-v1/openapi.json
pnpm build                       # tsc && vite build
```

## Layout

- `src/features/<feature>/` — one folder per feature: `wizard`, `jobs`, `player`, `zones`, `review`, `reports`, `sessions`, `timeline`, `model`, `auth`, `dev`.
- `src/shared/` — `api/client.ts` (openapi-fetch), `i18n/`, `geometry/`, `state/` (Zustand), `ui/`, `types/`.
- `src/contracts/api.ts` — **generated**, never hand-edit.
- `src/test-setup.ts` — loaded via `vite.config.ts` `test.setupFiles`.
- Path alias: `@/` -> `src/`.

## Conventions

- Tests live **next to** the feature: `src/features/zones/ZoneEditor.test.tsx`.
- EN and VI strings land **together** in `src/shared/i18n/translations.ts`. Never ship an English-only label.
- Unavailable states are first-class UI: `PARTIAL`, `UNKNOWN`, `STALE` and "no calibration" each render distinctly. Never render a zero where evidence is missing.
- Heat maps are labelled `IMAGE_SPACE`. Never call them geographic, and never present people/m².
- Raw model scores are hidden or explicitly labelled "raw model score" — never rendered as a percentage value.
- Talk to the API only through `shared/api/client.ts`, typed by the generated `paths`.
- Tailwind utility classes inline; combine with `clsx` / `tailwind-merge`.

## Testing notes

- Mock the API client and Zustand stores; wrap in the i18n provider (see `src/shared/i18n/LanguageContext.test.tsx` and existing feature tests for the pattern).
- Prioritise error/unavailable paths — they are the product's safety story.
- See the `frontend-testing` skill for the full recipe.

## Never do

- Hand-edit `pnpm-lock.yaml` or `src/contracts/api.ts`.
- Add a dependency without asking the maintainer.
- Describe a count as anything other than visible detected people: it is not occupancy, not attendance, not capacity, not density, and not waiting time. `scripts/semantic_lint.py` enforces this in EN and VI.
