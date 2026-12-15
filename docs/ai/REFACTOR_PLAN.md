# CrowdSight refactor plan

> **STATUS: PROPOSAL — NOT APPROVED FOR EXECUTION.**
> This document plans the split of CrowdSight's large files. No step here has been carried out. Per `AGENTS.md`, any refactor over ~300 changed lines in one file needs explicit maintainer approval. Ask before starting, and get sign-off per file, not once for the whole document.

- **Branch:** `chore/revive-and-ai-workspace`
- **Date:** 2026-12-15
- **Baseline for all checks:** backend 88% coverage / 229 tests, frontend 15 files / 61 tests, `tsc --noEmit` clean, OpenAPI snapshot byte-identical.

## Targets

Measured with `wc -l`. `web/src/contracts/api.ts` (2,325 lines) is **generated** and excluded.

| # | File | Lines | Existing tests | Risk | Effort | Priority |
|---|---|---:|---:|---|---|---|
| 1 | `web/src/App.tsx` | 1,637 | 4 | **High** | L | 1st — highest pain, unblocks others |
| 2 | `src/crowdsight/service/api/routers/analytics.py` | 724 | 95% cov | **Low** | M | 2nd — safest, best ratio |
| 3 | `web/src/features/reports/ExecutiveReportModal.tsx` | 757 | 3 | Medium | M | 3rd |
| 4 | `web/src/features/wizard/NewSessionWizard.tsx` | 734 | 1 | **High** | M | 5th — thinnest coverage |
| 5 | `web/src/features/zones/ZoneEditor.tsx` | 719 | 2 | **High** | L | 6th — canvas geometry |
| 6 | `web/src/features/review/ReviewWorkspace.tsx` | 624 | 21 | Low | S | 4th — already well covered |
| 7 | `web/src/features/sessions/SessionLibrary.tsx` | 551 | 5 | Low | S | 7th — optional |

**Recommended stopping point if only part is approved: items 1 and 2.** Together they remove the worst human and agent pain (a 1,637-line God component and the largest router) and account for most of the benefit. Items 4 and 5 carry the highest regression risk per line and should not start until their characterization gap is closed.

---

## 1. `web/src/App.tsx` — 1,637 lines

### Current responsibilities

A single `AppContent` component (lines 122–1,628) carrying **17 `useState` hooks**, 5 `useEffect` blocks, hand-rolled history/popstate routing, three dataset loaders, inline count re-derivation, and the render branch for all 7 views.

### Seams

- **Routing** — `currentView`/`selectedSessionId` plus `popstate` handling and the nav bar (lines 1,070–1,145).
- **View branch** — 7 independent `currentView === '...'` blocks (1,153–1,387), each already delegating to a feature component.
- **Server state** — sessions, media catalog, zone sets, model profile; belongs in React Query, not `useState`.
- **Fixture datasets** — `dataset150`, `datasetSample`, `datasetCrowd6` plus `normalizeDataset`.
- **Reanalysis form** — 4 `useState` hooks (`reanalyzeTarget/Stride/Confidence/Model`) that are one modal's local state.
- **Domain logic that should not be here** — `isPointInPolygon` (line 36) and the count re-derivation at 787–800 and 900–912 (**finding F-10**).

### Risks

- Hook order and effect dependencies: the `ReviewWorkspace` loop (fixed in `6d7a511`) proves this codebase is sensitive to identity-unstable dependencies. Every extraction must preserve dependency arrays exactly.
- Routing/history: `App.test.tsx` covers popstate back-navigation. That test must pass **untouched** throughout.
- `any`-typed boundaries: F-04 and F-05 both occurred in `any` code here. Typing them is valuable but is a **behaviour change**, so it belongs in its own commit, never inside a move.

### Target structure

```
web/src/app/
  App.tsx                 ~80    providers + shell only
  routing/
    useAppRouting.ts      ~90    currentView, selectedSessionId, popstate, navigateTo
    AppNav.tsx            ~110   nav bar
    AppRoutes.tsx         ~130   the 7-way view branch, props only
  state/
    useSessionsData.ts    ~120   sessions/media/zoneSets/modelProfile via React Query
    useFixtureDatasets.ts ~130   dataset loaders + normalizeDataset
  reanalysis/
    ReanalyzeModal.tsx    ~160   owns its 4 state hooks
    useReanalyze.ts       ~70
web/src/shared/geometry/
  pointInPolygon.ts       ~25    moved from App.tsx:36 (geometry/ already exists)
```

### Steps

Each step is one commit, independently green.

1. **Characterize first.** Extend `App.test.tsx` from 4 to ~12 tests: each view renders, nav switches views, popstate restores the prior view, a session selection reaches `ReviewWorkspace`, and an unavailable dataset does not render a zero. **Blocking prerequisite.** (M, low risk)
2. Move `isPointInPolygon` to `shared/geometry/pointInPolygon.ts`, re-export from `App.tsx`. Pure function, no behaviour change. (S, low)
3. Extract `useFixtureDatasets` — loaders plus `normalizeDataset`. Keep the returned object shape identical. (M, medium)
4. Extract `ReanalyzeModal` + `useReanalyze`, moving its 4 state hooks with it. Self-contained. (M, low)
5. Extract `AppNav`. Presentational; props in, callbacks out. (S, low)
6. Extract `useAppRouting`. **Riskiest step** — preserve the `popstate` listener's add/remove lifecycle and `history.pushState` payload shape exactly. (M, **high**)
7. Extract `AppRoutes`. Mechanical once 3–6 are done. (M, medium)
8. Move server state to React Query (`useSessionsData`). **Behaviour-adjacent**, so it needs its own review; do not bundle with a move. (L, **high**)
9. Delete temporary re-exports, update call sites. (S, low)

Stop after step 7 if effort runs out: that alone takes `App.tsx` under ~300 lines. Step 8 is independently valuable and can be deferred indefinitely.

### Per-step verification

```bash
cd web && pnpm run check     # tsc + vitest, with tests UNMODIFIED after step 1
```

---

## 2. `src/crowdsight/service/api/routers/analytics.py` — 724 lines

### Current responsibilities

Nine routes spanning four unrelated resources: trends, peaks, quality summary, heat maps (generate + download), notes (CRUD), and export.

### Why this is the safest target

Already at **95% coverage**, and `tests/unit/test_api_openapi_snapshot.py` makes any accidental contract change fail loudly. The domain work already lives in `service/analytics/*`; this file is transport only.

### Target structure

```
src/crowdsight/service/api/routers/analytics/
  __init__.py       ~25   aggregates sub-routers, preserves the public `analytics_router`
  _common.py        ~40   _get_session_or_404 + shared response models
  trends.py        ~140   GET /trends
  peaks.py          ~60   GET /peaks
  summary.py       ~110   GET /summary
  heatmaps.py      ~140   POST /heatmaps, GET /heatmaps/{artifact_id}
  notes.py         ~110   GET/POST/DELETE /notes
  export.py         ~90   GET /export
```

### Hard constraint

Route paths, status codes, response models, **and operation IDs** must not move. FastAPI derives `operationId` from the function name, so **do not rename the route functions** — a rename silently changes `openapi.json` and regenerates the whole TS client.

### Steps

1. Create the package, move `_get_session_or_404` and shared models into `_common.py`, keep everything else in place. (S, low)
2. Move `notes.py`, then `export.py`, then `peaks.py`, then `summary.py`, then `trends.py`, then `heatmaps.py` — **one commit each**, lowest-coupling first. (S each, low)
3. Reduce `__init__.py` to router aggregation; confirm `from ...routers import analytics_router` still resolves. (S, low)

### Per-step verification

```bash
.venv/Scripts/python.exe scripts/export_openapi.py
git diff --exit-code contracts/app-v1/openapi.json    # MUST be empty
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/mypy.exe src/crowdsight/service          # must stay 0 errors
```

A non-empty snapshot diff means the contract moved: revert and investigate.

---

## 3. `ExecutiveReportModal.tsx` — 757 lines

### Seams
Chart rendering (hand-built SVG), the per-zone summary table, the timeline table, note rendering, and export triggers.

### Risks
Holds the **F-06 gap-handling fix** (`e70a2a2`): gaps break the trend line into segments instead of plotting `y=0`. Any chart extraction must preserve that, or the zero-for-unknown bug returns silently in a sales-facing artifact.

### Target structure
```
web/src/features/reports/
  ExecutiveReportModal.tsx   ~140   shell + tab state
  charts/ZoneTrendChart.tsx  ~200   SVG chart INCLUDING segment-gap logic
  charts/chartScales.ts       ~60   pure scale/extent helpers
  tables/ZoneSummaryTable.tsx ~120
  tables/TimelineTable.tsx    ~120
  reportUtils.ts              (unchanged)
```

### Steps
1. Add a characterization test asserting a gap produces **more than one** `<polyline>` for a zone, and that no gap cell renders `0`. **Blocking.** (S, low)
2. Extract `chartScales.ts` (pure). (S, low)
3. Extract `ZoneTrendChart`, carrying the gap logic verbatim. (M, **high**)
4. Extract the two tables, one commit each. (S, low)

---

## 4. `NewSessionWizard.tsx` — 734 lines  ·  5. `ZoneEditor.tsx` — 719 lines

Grouped because both share the same blocker: **1 and 2 tests respectively** for the two most interaction-heavy components in the app.

**Do not refactor either until characterization tests exist.** Splitting a 700-line interactive component on the strength of one smoke test is how silent regressions ship.

### `NewSessionWizard` — proposed
```
wizard/NewSessionWizard.tsx  ~130   step orchestration
wizard/steps/SelectMediaStep.tsx     ~130
wizard/steps/SelectZoneSetStep.tsx   ~110
wizard/steps/ModelOptionsStep.tsx    ~150
wizard/steps/ConfirmStep.tsx         ~120
wizard/useWizardState.ts             ~100
```
Prerequisite: ~8 tests — forward/back across every step, validation blocking advance, model identity and `EXPERIMENTAL_NO_APPROVAL` shown at confirm, submit payload shape. (M, low risk to add)

### `ZoneEditor` — proposed
```
zones/ZoneEditor.tsx          ~150   layout + mode state
zones/canvas/ZoneCanvas.tsx   ~220   SVG/pointer interaction
zones/canvas/polygonMath.ts    ~80   pure vertex helpers -> shared/geometry
zones/ZoneList.tsx            ~130
zones/useZoneDraft.ts         ~120
```
Prerequisite: ~8 tests — draw a polygon, move a vertex, delete a zone, reject a <3-vertex polygon, and confirm overlay coordinates stay in source-image space after a resize. The last is the subtle one: overlay alignment is a documented product requirement.

Extract `polygonMath.ts` first — it is pure, testable, and low risk even before the rest.

---

## 6. `ReviewWorkspace.tsx` — 624 lines

Best risk profile of the frontend targets: **21 tests** already pin the safety story (UNKNOWN/STALE/NOT_FULLY_OBSERVED never render zero, viewer RBAC, provenance, no geographic framing).

```
review/ReviewWorkspace.tsx      ~160   layout + tab state
review/tabs/ZonesTab.tsx        ~120
review/tabs/PeaksTab.tsx         ~80
review/tabs/NotesTab.tsx        ~140
review/tabs/ProvenanceTab.tsx    ~90
review/useSessionNotes.ts        ~80   notes state + the F-fixed content-key effect
```

Carry the `initialNotesKey` effect (`6d7a511`) into `useSessionNotes.ts` **verbatim, with its comment**. Reverting to `[initialNotes]` reintroduces the infinite render loop.

## 7. `SessionLibrary.tsx` — 551 lines

Lowest priority. Split into `SessionLibrary.tsx` / `SessionTable.tsx` / `SessionFilters.tsx` / `useSessionFilters.ts` only if it is being actively worked on.

---

## Sequencing

```
Item 1 (App.tsx)      step 1 characterize ──> steps 2-7 ──> [step 8 React Query, optional]
Item 2 (analytics.py) independent, can run fully in parallel (different language, no overlap)
Item 3 (Reports)      after item 1 step 1; chart test is its own blocker
Item 6 (Review)       independent, already covered
Items 4,5 (Wizard/Zones)  BLOCKED on characterization tests
Item 7 (Sessions)     opportunistic
```

Items 1 and 2 touch disjoint files and may proceed simultaneously. Items 3 and 6 touch `features/reports` and `features/review` and are safe alongside item 1 **after** its step 1, since item 1 only changes `App.tsx` imports.

**Do not run two agents inside `web/src/app/` at once** — steps 2–7 of item 1 are strictly sequential.

## Rules for every step

1. **Characterization first.** If the target's behaviour is not pinned, writing the test *is* the step.
2. **Tests must pass unmodified.** A test edited to make a refactor pass means behaviour changed — stop and split the change.
3. **One unit per commit**, `refactor:` prefixed, independently green.
4. **No bug fixes inside a move.** Log to `docs/ai/FINDINGS.md` and fix separately with its own failing test.
5. **No renames of public exports or route functions** in the same commit as a move. Use temporary re-exports.
6. **Coverage must not drop**, and semantic lint must stay green (EN+VI copy stays paired when it moves).
7. Any step exceeding ~300 changed lines in one file **requires fresh maintainer approval**.

## Rollback

Each step is one commit touching few files, so `git revert <sha>` is clean. If a step goes wrong mid-way: `git checkout -- <paths>`. Because temporary re-exports keep import paths stable until the final cleanup, abandoning the sequence part-way leaves a working tree.

## Definition of done per item

- [ ] Every file under ~300 lines, one responsibility each.
- [ ] Tests pass **without having been modified**.
- [ ] Backend: `git diff --exit-code contracts/app-v1/openapi.json` is empty; mypy strict 0 errors.
- [ ] Frontend: `pnpm run check` green.
- [ ] Coverage >= the pre-refactor number.
- [ ] `bash scripts/ai/verify.sh --full` green.
