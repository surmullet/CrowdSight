---
name: api-contract-change
description: Use when adding or changing any FastAPI route, request body, response model, status code, or error envelope in src/crowdsight/service/api/. Covers regenerating the OpenAPI snapshot, updating the snapshot test, running the TypeScript codegen, and keeping web/src/shared/api/client.ts in sync.
---

# Changing the app API contract

`contracts/app-v1/openapi.json` is **generated and snapshot-tested**, and `web/src/contracts/api.ts` is generated from it. Changing a route without regenerating both breaks CI on the snapshot test, the frontend typecheck, or both.

## The order matters

```bash
# 1. Edit the route / response model
#    src/crowdsight/service/api/routers/<router>.py
#    src/crowdsight/service/domain/models.py

# 2. Regenerate the OpenAPI snapshot (NEVER hand-edit the JSON)
make openapi

# 3. Confirm the snapshot test agrees
.venv/Scripts/python.exe -m pytest tests/unit/test_api_openapi_snapshot.py -v

# 4. Regenerate the typed client surface
cd web && pnpm codegen:api        # -> src/contracts/api.ts

# 5. Update the hand-written client wrapper if paths/shapes moved
#    web/src/shared/api/client.ts

# 6. Test BOTH sides
bash scripts/ai/verify.sh --full
```

Step 2 equivalent, if `make` is unavailable:

```bash
.venv/Scripts/python.exe -c "import json; from crowdsight.service.api.app import app; open('contracts/app-v1/openapi.json','w').write(json.dumps(app.openapi(), indent=2))"
```

## Rules

- **Never hand-edit** `contracts/app-v1/openapi.json` or `web/src/contracts/api.ts`. A `PreToolUse` hook blocks the former.
- Both generated files are committed **in the same commit** as the route change, so the diff is reviewable.
- Additive changes (new optional field, new route) are safe. **Ask the maintainer before** renaming/removing a field, changing a status code, or altering the error envelope — those are breaking for the frontend and for `contracts/v1` consumers.
- Breaking changes need a **new contract version**, not an in-place edit.
- Keep the error envelope consistent with `src/crowdsight/service/api/errors.py`.
- Never add a route that accepts a client-supplied server filesystem path. Media is addressed by a **server-managed reference** (see `storage/media_registry.py`, `storage/proxy.py`).

## Checklist for a new route

- [ ] Typed pydantic request/response models (mypy strict must pass).
- [ ] Correct RBAC dependency from `api/deps.py` — check the role requirement deliberately.
- [ ] Error paths return the shared envelope, not bare strings.
- [ ] Tests: happy path, auth denial (401/403), validation failure (422), not-found (404).
- [ ] `make openapi` run and the snapshot diff inspected — it should contain *only* your change.
- [ ] `pnpm codegen:api` run; frontend typecheck green.
- [ ] Any new UI copy has EN + VI.

## Related

- `observation-contract` skill — for the v1 per-frame producer schema (different, stricter contract).
- `backend-testing` skill — for the `create_app()` + `TestClient` pattern.
- The `contract-guardian` subagent reviews schema/fixtures/snapshot/client drift.
