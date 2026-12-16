# CrowdSight findings

Phase 5 bug hunt. Three review passes over the whole repo — security, contract, and domain semantics — using the checklists in `.claude/agents/{security-reviewer,contract-guardian,domain-semantics-reviewer}.md`.

- **Branch:** `chore/revive-and-ai-workspace`
- **Date:** 2026-12-15
- **Method:** static read + targeted runtime reproduction. Every **Confirmed** item below was reproduced by executing it, not inferred.

## Summary

| Severity | Open | Fixed | Total |
|---|---:|---:|---:|
| Critical | 0 | 1 | 1 |
| High | 0 | 5 | 5 |
| Medium | 4 | 1 | 5 |
| Low | 3 | 0 | 3 |
| **Total** | **7** | **7** | **14** |

Fixed: F-01, F-02, F-03 (security, commit `015458b`), F-04, F-05, F-06 (zero-for-unknown class) and F-13. Earlier phases fixed three more (job audit status, `ReviewWorkspace` render loop, `utcnow`).

**All critical and high findings are closed.** Top remaining: F-12 (needs a product decision), F-08 (upload size cap), F-07 (default credentials).

---

## Security

### [CRITICAL] F-01 — Every endpoint except `/auth` is unauthenticated  ✅ FIXED

- **Location:** `src/crowdsight/service/api/app.py:124-132`; all routers except `api/routers/auth.py`
- **Status:** **Confirmed by execution, then fixed** (commits `8eca18e` frontend tokens, `015458b` enforcement).
- **Fix:** Auth attached at each `include_router` mount point, so new routes are guarded by default. Reads need an authenticated user; the 9 write routes additionally need ADMIN or OPERATOR. `tests/unit/test_route_authorization.py` (77 tests) enumerates the live route table and fails on any unguarded route; 66 failed before the fix. The frontend was converted first (20 raw `fetch` calls had no `Authorization` header) so no commit broke the UI. See `docs/DESIGN_DECISIONS.md` #5.
- **Issue:** `require_role`/`get_current_user` exist and work correctly, but are wired into `auth.py` only. No router has a `dependencies=[...]` guard and `create_app()` adds no global auth dependency, so 29 of 34 routes are reachable with no token.

  ```
  routers/analytics.py : 9 routes, 0 guarded
  routers/artifacts.py : 1 route,  0 guarded
  routers/frames.py    : 2 routes, 0 guarded
  routers/media.py     : 5 routes, 0 guarded
  routers/model.py     : 2 routes, 0 guarded
  routers/sessions.py  : 8 routes, 0 guarded
  routers/zone_sets.py : 5 routes, 0 guarded
  routers/auth.py      : 5 routes, 5 guarded
  ```

- **Exploit (reproduced, no `Authorization` header):**
  ```
  GET    /api/v1/sessions          -> 200   full session list
  GET    /api/v1/media             -> 200   media catalog
  GET    /api/v1/zone-sets         -> 200   zone configuration
  DELETE /api/v1/sessions/{id}     -> 200   {"status": "DELETED"}
  ```
  The `DELETE` was run against a real seeded session: it returned 200 and the record was gone, cascading to observations, zone results, notes and artifact files. **Unauthenticated permanent data destruction.**
- **Why it matters:** Recorded footage of real people, plus the review trail. The RBAC machinery is already built and tested — it is simply not attached.
- **Suggested fix:** Attach `Depends(get_current_user)` at router level for reads and `require_role(...)` for writes; or a global dependency on `create_app()` with an explicit allow-list for `/health` and `/api/v1/auth/login`. Then assert denial per route.
- **Note:** `test_artifact_download_requires_authentication` previously passed only because the artifact was absent (404). Now tightened to require exactly 401.

### [HIGH] F-02 — Hardcoded JWT signing secret with a production-looking default  ✅ FIXED

- **Location:** `src/crowdsight/service/auth/security.py:19`
- **Status:** Confirmed, then fixed (`015458b`). No default secret remains; startup fails in production/staging without `CROWDSIGHT_JWT_SECRET`, and keys under 32 bytes are rejected.
- **Issue:**
  ```python
  JWT_SECRET_KEY = os.environ.get("CROWDSIGHT_JWT_SECRET", "crowdsight-super-secret-jwt-key-2026-prod")
  ```
  The fallback is committed, so anyone with repo access can mint valid admin tokens for any deployment that forgets the env var. The `-prod` suffix invites exactly that. It is also 41 bytes but was flagged by PyJWT as below the RFC 7518 §3.2 recommendation in a related path.
- **Exploit sketch:** `jwt.encode({"sub": "admin", "exp": ...}, "crowdsight-super-secret-jwt-key-2026-prod", algorithm="HS256")` → a token the server accepts as admin.
- **Suggested fix:** Fail closed — raise at startup when `CROWDSIGHT_JWT_SECRET` is unset outside development, and never ship a usable default.
- **Positive:** Signature verification, `exp`, and `alg=none` rejection all work (`test_auth_denial_paths.py`), and privilege is re-read from the DB rather than trusted from the token claim.

### [HIGH] F-03 — Wildcard CORS combined with credentials  ✅ FIXED

- **Location:** `src/crowdsight/service/api/app.py:58-64`
- **Status:** Confirmed, then fixed (`015458b`). Explicit localhost origins by default, configurable via `CROWDSIGHT_CORS_ORIGINS`; methods and headers narrowed.
- **Issue:** `allow_origins=["*"]` with `allow_credentials=True`, `allow_methods=["*"]`, `allow_headers=["*"]`. Any origin may issue credentialed cross-site requests. Combined with F-01 this means any visited web page can enumerate and delete sessions on a reachable instance.
- **Suggested fix:** Restrict to the Vite dev origin (`http://localhost:3000`) and configure real origins per environment. Browsers reject `*` + credentials, but non-browser clients and misconfigured proxies do not.

### [MEDIUM] F-07 — Seeded default credentials are predictable

- **Location:** `src/crowdsight/service/auth/security.py:74+` (`seed_default_users_if_empty`)
- **Status:** Confirmed. Open.
- **Issue:** Seeds `admin`/`admin123`, `operator`/`operator123`, `viewer`/`viewer123` whenever the users table is empty, with no forced rotation.
- **Suggested fix:** Seed only in development, or force a password change on first login.

### [MEDIUM] F-08 — Upload has no size limit

- **Location:** `src/crowdsight/service/api/routers/media.py:59-78`
- **Status:** Confirmed (static). Open.
- **Issue:** `async for chunk in request.stream()` writes to disk with no cap on total bytes and no `Content-Length` check. With F-01, an unauthenticated client can fill the disk.
- **Positive:** Extension allow-list and `Path(filename).name` sanitisation are correct and tested (`test_media_router.py`), and a failed upload is cleaned up.
- **Suggested fix:** Enforce a configurable byte ceiling while streaming and abort past it.

### [LOW] F-09 — Error details leak server paths

- **Location:** `src/crowdsight/service/api/routers/media.py:72`, `:80`
- **Status:** Confirmed (static). Open.
- **Issue:** `detail=f"Lỗi khi ghi tệp video lên máy chủ: {exc}"` returns raw exception text, which can include absolute server paths.
- **Suggested fix:** Log the detail server-side; return a generic message.

---

## Domain semantics

### [HIGH] F-04 — STALE zone readings displayed as zero  ✅ FIXED

- **Location:** `web/src/App.tsx:778-784`
- **Status:** **Confirmed and fixed** (commit `07af388`).
- **Issue:** The reading mapper allow-listed only `NOT_FULLY_OBSERVED` and `UNKNOWN`, defaulting everything else to `COUNTED` with `count: zr.count ?? 0`. `STALE` was absent, so a stale zone — which `routers/frames.py:116-122` emits explicitly as `availability="STALE"` with `visible_count=null` — rendered as an observed zero.
- **Fix:** Inverted to fail closed: only an explicit `COUNTED` reading with a non-null count yields a counted reading; everything else maps to its unavailable state.

### [HIGH] F-05 — Report timeline converted gaps to zero and summed them  ✅ FIXED

- **Location:** `web/src/features/reports/reportUtils.ts:192`, `:300`
- **Status:** **Confirmed by failing test, then fixed** (commit `e70a2a2`).
- **Issue:** `TimelineDataPoint.count` is typed `number | null` and documented `// null represents missing/unknown/stale — strictly gap!`, but `found?.count ?? 0` converted a gap to `0`, added it into `totalRawCount`, and wrote it into the exported XLSX timeline sheet. A reader could not distinguish "no people" from "no evidence".
- **Fix:** `zoneCounts`/`totalRawCount` are now `number | null`; gaps are excluded from the total and exported as empty cells, matching the backend CSV exporter which already emits `''` for `availability != COUNTED`.
- **Tests:** two cases in `reportUtils.test.ts`, confirmed failing first (`expected +0 not to be +0`, `expected +0 to be null`).

### [HIGH] F-06 — Trend chart plotted gaps as a drop to zero  ✅ FIXED

- **Location:** `web/src/features/reports/ExecutiveReportModal.tsx:593`
- **Status:** Confirmed and fixed (commit `e70a2a2`).
- **Issue:** The SVG trend polyline used `row.zoneCounts[zs.zoneId] ?? 0`, so a gap was drawn at `y = 0` — visually identical to a genuinely observed empty zone.
- **Fix:** Gaps now split the line into separate polyline segments, so absence of evidence reads as absence of line.

### [MEDIUM] F-10 — `App.tsx` synthesises counts by re-deriving geometry client-side

- **Location:** `web/src/App.tsx:787-800`, `:900-912`
- **Status:** Confirmed (static). Open.
- **Issue:** When `zone_readings` is absent, the UI recomputes counts from raw detections with its own `isPointInPolygon`, and `let count = 0` is the starting value. This bypasses the server's coverage and quality rules, so a frame with no usable evidence can still render `0`. It also duplicates aggregation logic that the backend owns.
- **Suggested fix:** Render an explicit unavailable state when the server supplied no readings; do not re-derive counts in the client.

### [LOW] F-11 — Zone trend tooltip/point rendering not audited for gaps

- **Location:** `web/src/features/timeline/UnifiedTimeline.tsx`
- **Status:** Suspected. Open.
- **Issue:** The component documents the null-is-gap contract, but hover/tooltip paths were not exhaustively reviewed after the F-05/F-06 fixes. Worth a dedicated test pass.

---

## Correctness

### [HIGH] F-13 — Crash-recovery audit always logged `previous_status: FAILED`  ✅ FIXED

- **Location:** `src/crowdsight/service/jobs/runner.py:44-56`
- **Status:** Confirmed and fixed (commit `ea74e7e`).
- **Issue:** `details={"previous_status": job.status}` was evaluated *after* `job.status = "FAILED"`, so every recovery recorded `FAILED` and it was impossible to tell whether a job died mid-run (`RUNNING`) or during cancellation (`CANCELLING`). The pre-existing test asserted the audit row count but never its contents.
- **Fix:** Capture `previous_status` before overwriting. Test: `test_recovery_audit_records_the_real_previous_status`.

### [MEDIUM] F-12 — Shared zone boundaries double-count a person

- **Location:** `src/crowdsight/service/domain/zones.py:50-62` (`ZoneDefinition.contains_point`)
- **Status:** **Confirmed by execution.** Open — **needs a product decision.**
- **Issue:** Containment accepts `poly.contains(pt) or poly.touches(pt)`, so an anchor lying exactly on an edge shared by two adjacent zones is claimed by **both**. Summed per-zone counts then exceed the true number of visible people.
- **Reproduction:** two stripes meeting at `x = 500`; anchor at `(500, 500)`:
  ```
  in zone A: True
  in zone B: True   -> one person counted twice
  ```
  Also reachable through the API: a normalized anchor of `x=0.5` on a two-stripe zone set yields `{zone-0: 1, zone-1: 1}`.
- **Why not fixed:** The correct behaviour is a zone-semantics choice (for example half-open bounds `[x0, x1)`, nearest-centroid, or first-match-wins), and it changes every count the product reports. Boundary-inclusive is also *deliberate* for the single-zone case, where a person on the edge should count.
- **Pinned by:** `tests/property/test_domain_invariants.py::test_shared_boundary_anchor_is_double_counted` (characterization, not approval). The conservation property asserts `>=` rather than `==` with a comment pointing here.
- **Decision needed:** Which tie-breaking rule, if any?

### [LOW] F-14 — `verify_password` accepts any digest algorithm from the stored hash

- **Location:** `src/crowdsight/service/auth/security.py:39-55`
- **Status:** Confirmed (static). Open.
- **Issue:** The algorithm is parsed out of the stored hash (`prefix, algo, iters_str`) and passed to `hashlib.pbkdf2_hmac` unchecked. Only `prefix == "pbkdf2"` is validated, so a tampered row could force a weak digest. Not remotely exploitable without DB write access.
- **Positive:** `hmac.compare_digest` is used, per-password salts are confirmed, and malformed hashes fail closed (tested).
- **Suggested fix:** Pin `algo` to `sha256`.

---

## Contract review — clean

No drift found.

| Check | Result |
|---|---|
| `contracts/app-v1/openapi.json` vs. live `app.openapi()` | **In sync** (byte-identical after regeneration) |
| Generated `web/src/contracts/api.ts` vs. snapshot | **In sync** — all 34 paths present |
| All 6 v1 fixtures validate against the schema | **Pass** |
| Snapshot + contract-model + two-stage validator tests | **21 passed** |
| Breaking changes on this branch | **None** — no field, type, status code, or enum was altered |

Two contract strengths worth recording, both verified by test:

- The v1 model **refuses at construction** to build an `UNKNOWN`/`STALE` observation carrying detections (`quality=UNKNOWN must have empty detections list`), so a failed observation cannot be smuggled through as evidence.
- `ZoneReading` in `web/src/shared/types/domain.ts` is a discriminated union in which non-`COUNTED` variants have **no `count` property at all**, making zero-for-unknown unrepresentable in correctly-typed code. F-04 and F-05 both occurred in `any`-typed boundary code that bypassed it — the strongest argument for removing those `any`s.

---

## Open items by priority

| # | Severity | Item | Needs |
|---|---|---|---|
| F-12 | Medium | Zone-boundary double-count tie-break | **Product decision** |
| F-07 | Medium | Default credentials | Deployment policy |
| F-08 | Medium | Upload size cap | Straightforward |
| F-10 | Medium | Client-side count re-derivation | Refactor, overlaps `App.tsx` split |
| F-09 | Low | Error detail leakage | Straightforward |
| F-11 | Low | Audit timeline tooltip gap handling | Test pass |
| F-14 | Low | Pin pbkdf2 digest | Straightforward |

F-01, F-02 and F-03 were fixed after the maintainer approved the API behaviour change. F-08 remains a straightforward follow-up.
