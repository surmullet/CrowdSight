# Screenshots

Images referenced by the root `README.md`. Capture these from a local dev run
(`make dev` + `cd web && pnpm dev`, then log in as `admin` / `admin123`).

Keep them under ~500 KB each; PNG for UI, GIF/WebP only if motion is essential.

## Needed

| File | What it must show | Why |
|---|---|---|
| `review-workspace.png` | The operator review screen: video replay with person boxes, the zone panel, and the count trend. | The single "what is this product" image. |
| `unavailable-vs-zero.png` | **The money shot.** One zone showing a genuine `0` (fully observed, empty) next to a zone showing an unavailable state (`UNKNOWN` or `STALE`). | Proves the core thesis in one frame: missing evidence is visibly *not* zero. Worth more than three paragraphs. |
| `model-status.png` | The model status panel with `EXPERIMENTAL_NO_APPROVAL`, the profile/checkpoint SHA-256 hashes, and operational alerts shown as locked. | Shows provenance tracking and the fail-closed gate. |
| `zone-editor.png` | The zone editor with a polygon drawn over a source frame. | Shows the image-space zone configuration. |

Optional: `heatmap.png` — the `IMAGE_SPACE` heat map overlay, clearly labelled as
relative visual concentration.

## How to produce `unavailable-vs-zero.png`

The contrast needs two zones in different states at the same timestamp. Easiest
route is the dev states page, which renders the quality states without needing a
real job:

```
http://localhost:3000  ->  nav: "Dev States"
```

Alternatively, run a synthetic session and seek to a frame whose quality is
`PARTIAL`: zones in `fully_observed_zones` carry counts, and the rest render
unavailable.

Crop tightly to the zone panel so both states are legible side by side, and
annotate with an arrow or caption if the distinction is not obvious at a glance.
