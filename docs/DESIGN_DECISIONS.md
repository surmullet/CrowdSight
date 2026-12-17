# Design decisions

The decisions that shaped CrowdSight, and what each one cost. Every claim here is checkable — the file:line references and commands are real, and the tests named can be run.

Context first: a held-out fixed-camera diagnostic showed the detector finding **9 people against 651 annotated person locations across 153 frames**. Most decisions below follow from taking that number seriously instead of re-tuning until it looked better.

---

## 1. An unavailable count is not zero — and the type system enforces it

**Context.** A crowd system has two very different states that look identical on screen: "I observed this zone and nobody was there" and "I could not observe this zone." Conflating them is the failure mode that makes a monitoring product dangerous, because an operator reads a confident `0` as evidence of an empty area.

**Options considered.**

1. A nullable `count` field, with a documented rule that `null` means unavailable.
2. A sentinel value such as `-1`.
3. A discriminated union where non-counted states have no `count` field at all.

**Choice.** Option 3, at every layer that touches a count.

A sentinel is the worst of the three: `-1` arithmetic silently poisons sums and averages. A nullable field is better but relies on every call site remembering to check — and `?? 0` is one keystroke away.

The union makes the mistake **unrepresentable** rather than merely discouraged ([`web/src/shared/types/domain.ts:12`](../web/src/shared/types/domain.ts)):

```ts
export type ZoneReading =
  | { status: 'COUNTED';            count: number; zoneId: string; zoneName: string; ... }
  | { status: 'NOT_FULLY_OBSERVED'; zoneId: string; zoneName: string }
  | { status: 'UNKNOWN';            zoneId: string; zoneName: string; reasonCode?: string }
  | { status: 'STALE';              zoneId: string; zoneName: string; staleGapSeconds: number };
```

`reading.count` does not compile unless you have narrowed `status` to `'COUNTED'`.

Because one type cannot protect data crossing process boundaries, the same rule is enforced **five** times:

| Layer | Mechanism | Location |
|---|---|---|
| Producer schema | Rejects `UNKNOWN`/`STALE` carrying detections, at construction | [`domain/models.py:163`](../src/crowdsight/service/domain/models.py) |
| Database | `CHECK` constraint ties `visible_count` to `availability` | [`storage/models.py:159`](../src/crowdsight/service/storage/models.py) |
| Export | CSV writes `""`, never `0`, when not `COUNTED` | [`analytics/exports.py:112`](../src/crowdsight/service/analytics/exports.py) |
| UI types | Discriminated union, above | `shared/types/domain.ts` |
| Tests | Hypothesis properties over generated inputs | [`tests/property/test_domain_invariants.py`](../tests/property/test_domain_invariants.py) |

**Consequence.** This was not theoretical defence. During the audit, **three** zero-for-unknown bugs were found — and every one of them lived in code that had escaped the union through `any`:

- `App.tsx` omitted `'STALE'` from its status allow-list, so a stale zone (which the API sends with `visible_count: null`) rendered as `0`. Fix: `07af388`.
- `reportUtils.ts` used `found?.count ?? 0`, turning a documented gap into a zero, summing it into the row total, and writing it to the exported spreadsheet. Fix: `e70a2a2`.
- `ExecutiveReportModal.tsx` plotted that gap at `y=0`, drawing a line that dived to the axis — visually identical to an observed empty zone. Fix: `e70a2a2`.

The lesson is the useful part: **the union worked exactly where it was applied, and failed exactly where `any` bypassed it.** The strongest argument for removing those `any` annotations is that all three bugs were found behind them.

**Cost.** Call sites are more verbose; you must narrow before reading a count. Worth it.

---

## 2. The model ships gated, not hidden

**Context.** The diagnostic above is bad. The project still needed a demonstrable end-to-end system.

**Options considered.**

1. Re-tune until the number improves, then report the better number.
2. Report training/validation metrics and omit the held-out diagnostic.
3. Ship the model behind an explicit, fail-closed applicability gate and publish the bad number.

**Choice.** Option 3. [`assess_crowd_operating_use`](../src/crowdsight/detection/applicability.py) fails closed to `EXPERIMENTAL_NO_APPROVAL` unless exact site, view, profile, and checkpoint approval evidence is present. Operational alerts are disabled while unapproved, and the UI surfaces model identity and applicability to the operator rather than burying it.

Option 1 is tempting and wrong: tuning against the diagnostic set destroys its value as held-out evidence. Option 2 is how most undercounting models reach production.

**Consequence.** The product cannot claim what it cannot support. Metric density (people/m²) stays unavailable because `registration_valid` is false and no calibration exists; heat maps are labelled `IMAGE_SPACE` and never geographic.

**Cost.** The headline demo is less impressive — the honest framing is "experimental replay," not "crowd analytics platform." That is the correct trade for a system that could inform safety decisions.

---

## 3. Domain language is a CI gate, not a style guide

**Context.** The count means "visible detected people in an observed zone." A whole family of nearby words — the crowd-measurement vocabulary this system is *not* entitled to use — implies measurements it does not make. In a bilingual (EN/VI) UI the drift happens in both languages, and reviewers typically read only one of them fluently. The exact banned list lives in [`scripts/semantic_lint_config.json`](../scripts/semantic_lint_config.json); it is deliberately not restated here, because this file is checked by the same linter.

**Options considered.** A glossary in the README; code review discipline; an automated check.

**Choice.** An automated check. [`scripts/semantic_lint.py`](../scripts/semantic_lint.py) scans `.py/.ts/.tsx/.md/.json`, fails the build on the banned terms in **both** English and Vietnamese, and also rejects patterns such as a `%` sign attached to `confidence`, which would imply a calibrated probability rather than a raw detector score.

Terms are permitted only inside an explicit negating phrase, so documenting the rule is possible but asserting the claim is not.

**Consequence.** It fires on real work, including mine. Writing `AGENTS.md` for this repo, my first draft used forbidden vocabulary in three places and the hook rejected the edit before it was committed. Two files that must enumerate the forbidden terms to be useful — the `domain-language` skill and the `domain-semantics-reviewer` agent — are explicitly exempted in config rather than being allowed to weaken the rule.

**Cost.** Occasional false positives, and an exemption list that needs judgment. Run it with `python scripts/semantic_lint.py`.

---

## 4. A boundary double-count, escalated first and then decided as policy

**Context.** Hypothesis property tests found that zone containment accepts `poly.contains(pt) or poly.touches(pt)` ([`domain/zones.py:55`](../src/crowdsight/service/domain/zones.py)). A person standing exactly on a boundary shared by two adjacent zones is therefore counted in **both**, so summing the per-zone counts can exceed the number of visible people.

Reproduced directly, with two zones meeting at `x=500` and an anchor at `(500, 500)`:

```
in zone A: True
in zone B: True   -> one person counted in both zones
```

**First response: characterize, don't fix.** Every candidate fix changes what a count *means* at a boundary, and with it every number the product reports. So the behaviour was pinned in a test, logged as F-12, and escalated as a product decision rather than quietly "improved" by whoever found it.

**Options considered.**

1. Half-open bounds such as `[x0, x1)`. This only makes sense for axis-aligned rectangles; zones here are arbitrary polygons.
2. Assign to the nearest zone centroid.
3. First match wins, in declaration order.
4. Keep boundary-inclusive containment, treat it as policy, and make it visible.

**Choice.** Option 4.

The validator already had a written policy for overlapping zones: *"Persons in overlapping regions will be counted in both zones."* A shared edge is the zero-area case of an overlap, so counting the person in both zones is consistent with that rule, not an exception to it.

The alternatives are worse:
- Option 3 makes a person's zone depend on the order zones were declared.
- Option 2 is arbitrary for unusually shaped zones.
- Option 1, applied to arbitrary polygons, can leave a person standing on a shared edge counted in *neither* zone, and that would under-report a zone.

Inclusive containment never under-reports any single zone, and the count is defined per zone, not as a site total.

**What actually changed.** The real gap was that the policy was invisible:
- The overlap warning tested `intersection.area > 1.0`, which a shared edge (zero area) never passes. The validator now also warns when zones *share a boundary*.
- The zone editor's warning now mentions shared edges.
- The spreadsheet column labelled *"Tổng Số Người Nhìn Thấy (Total)"* (total visible people) was renamed *"Tổng các vùng (Sum of zone counts)"*. With overlaps or shared edges, the sum of zone counts is not a count of people, and the old label claimed it was.

**Consequence.** `test_shared_boundary_anchor_is_double_counted` now documents the policy instead of an open question. Four validator tests cover shared edges, corner-only contact (no warning), separated zones, and overlaps. A report test makes sure the row total is never labelled as a number of people.

**Cost.** Summed zone counts can exceed the number of distinct people when zones overlap or share an edge. This is now stated wherever a sum appears instead of being hidden.

---

## 5. Authentication at the mount point, not the handler

**Context.** The audit found `require_role` and `get_current_user` fully implemented and tested — and wired into `routers/auth.py` only. **29 of 34 routes were reachable with no token.** An unauthenticated `DELETE /api/v1/sessions/{id}` returned `200` and permanently destroyed a session with full cascade to observations, zone results, notes, and artifact files.

**Options considered.**

1. Add a dependency to each of the 36 route handlers.
2. Authentication middleware with a path-based allow-list.
3. Dependencies attached at each `include_router(...)` call.

**Choice.** Option 3, in [`api/app.py`](../src/crowdsight/service/api/app.py).

Option 1 fails open: the 37th route is unguarded until someone remembers, which is exactly how this happened. Option 2 moves routing logic into string matching, which drifts from the actual route table.

Attaching at the mount point means a new route is **guarded by default**. Reads require an authenticated user; the nine state-changing routes additionally require `ADMIN` or `OPERATOR`, so a `VIEWER` cannot mutate analysis data.

**Consequence.** `tests/unit/test_route_authorization.py` (77 tests) enumerates the *live* route table and fails on any unguarded route, so this cannot silently regress. **66 of those tests failed before the fix.**

The ordering mattered: the frontend made 20 raw `fetch()` calls with no `Authorization` header, so enforcing server-side first would have broken the whole UI. Tokens were plumbed through the client first as a no-op (`8eca18e`), then enforcement landed (`015458b`) — each commit independently green.

One honest exception: `POST /zone-sets/validate` is a POST but pure computation over the request body, persisting nothing, so it requires authentication but no write role. Exempted explicitly in `READ_ONLY_POST_PATHS` rather than weakening the rule for everything.

**Cost.** Every client must now authenticate, including the demo. The offline role-switcher is gated behind `import.meta.env.DEV`, and the previous `'mock-demo-token-operator'` default was removed — a placeholder token would be rejected by the server and look like a broken app rather than a login prompt.

---

## 6. Generated artifacts are generated, never edited

**Context.** `contracts/app-v1/openapi.json` and `web/src/contracts/api.ts` are both derived — from the FastAPI route table, and from that JSON respectively. Hand-editing either produces a contract that does not match the server.

**Choice.** Both are committed (so diffs are reviewable) but only ever regenerated, and a `PreToolUse` hook blocks writes to them. Changing a route requires: edit → `make openapi` → update the snapshot test → `pnpm codegen:api` → test both sides.

**Consequence.** The snapshot test caught the auth change immediately and correctly — adding dependencies legitimately alters the spec. Regenerating produced a **purely additive** diff: an `Authorization` header parameter on 32 routes, with **zero** path, schema, or `operationId` changes, each verified explicitly before commit.

This is also why the refactor plan warns against renaming route functions: FastAPI derives `operationId` from the function name, so a rename silently rewrites the whole generated client.

**Cost.** A longer loop for API changes. It is the reason the contract and client have never drifted.

---

## 7. `make openapi` had to change too

A small decision worth recording because it was nearly a silent corruption.

The original `Makefile` target generated the spec with an inline `json.dumps(app.openapi(), indent=2)`, while `scripts/export_openapi.py` uses `indent=2, sort_keys=True` plus a trailing newline. Running `make openapi` would therefore have produced a **different byte stream** from the committed snapshot and failed the snapshot test for a formatting reason with nothing to do with the API.

The Makefile now calls the script, so there is exactly one generator. Verified: regenerating leaves `git diff --exit-code contracts/app-v1/openapi.json` empty.

---

## What I would do differently

- **Remove the `any` annotations at the API boundary first.** All three zero-for-unknown bugs hid behind them. The generated client types exist; the boundary code just does not use them yet.
- **Attach auth at the mount point from the start.** Guarded-by-default costs nothing on day one and is a security incident to retrofit.
- **Add characterization tests before features grow.** `NewSessionWizard` and `ZoneEditor` are the two most interaction-heavy components and have 1 and 2 tests; that is why [`REFACTOR_PLAN.md`](ai/REFACTOR_PLAN.md) blocks their refactor rather than scheduling it.
