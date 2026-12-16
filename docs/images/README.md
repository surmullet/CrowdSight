# Screenshots

Images used by the root `README.md`. Regenerate them with the capture script
instead of editing them by hand, so they always match the current UI.

```bash
make dev                                   # API on :8001 (synthetic data, local SQLite)
cd web && pnpm dev                         # UI on :3000
node web/scripts/capture-screenshots.mjs   # writes the PNGs below
```

The script logs in through the real `/api/v1/auth/login` endpoint, uses the
English locale (override with `CROWDSIGHT_LOCALE=vi`), and finds Chrome/Edge
automatically (override with `--chrome <path>`).

| File | Shows |
|---|---|
| `review-workspace.png` | Operator replay with person boxes, two zones, and per-zone visible counts |
| `state-valid-zero.png` | `VALID`: a fully observed zone that shows an affirmative **0** |
| `state-partial.png` | `PARTIAL`: only the observed zone is counted; the other shows count unavailable |
| `state-unknown.png` | `UNKNOWN`: no number is shown at all |
| `state-stale.png` | `STALE`: the evidence is too old to count |
| `model-status.png` | Profile and checkpoint SHA-256 (different values), raw threshold, applicability gate |
| `sessions.png` | Session library |
