---
name: domain-language
description: Use when writing or editing any user-facing copy, labels, report text, docs, comments, or i18n strings for CrowdSight. Lists forbidden and allowed terminology in English and Vietnamese, the EN/VI pairing rule, and how to run the semantic linter.
---

# Domain language rules

`scripts/semantic_lint.py` fails CI on wrong terminology. It scans `.py .ts .tsx .md .json .csv .jsonl`, skipping `tests/**`, `*.test.ts(x)`, `node_modules`, `dist`, and lockfiles. Config: `scripts/semantic_lint_config.json`.

```bash
.venv/Scripts/python.exe scripts/semantic_lint.py     # must print [PASS]
```

## The one sentence that matters

A count is **"visible detected people in an observed zone"** — not occupancy, not attendance, not capacity, not density.

## Forbidden terms

The linter flags these unless the line also carries an approved disclaimer phrase.

| Term | Language |
|---|---|
| `occupancy` | EN |
| `attendance` | EN |
| `sức chứa` (capacity) | VI |
| `độ đông` (crowdedness) | VI |
| `thời gian chờ` (waiting time) | VI |
| `bản đồ địa lý` (geographic map) | VI |

**Allowed only in a negating construction**, e.g. `not occupancy`, `occupancy is not`, `never interpret as attendance`, `không coi là sức chứa`, `tuyệt đối không coi là độ đông`, `không phải bản đồ địa lý`. Check `allowed_phrases` in the config for the exact accepted strings before writing a disclaimer — an unlisted paraphrase still fails.

## Forbidden patterns

| Pattern | Rule |
|---|---|
| `confidence: 87%` / `confidence=0.87%` | Confidence must **never** carry a `%` sign. |
| `độ tin cậy 87%` | Confidence is never calibrated reliability or a percentage. |

`confidence` is a **raw, uncalibrated model score**. Label it "raw model score" / "điểm thô của mô hình", or hide it.

## Say this instead

| Instead of | Write |
|---|---|
| occupancy / attendance / headcount | visible detected people; visible count |
| crowd density, people/m² | *unavailable without calibration* (`density_status: UNAVAILABLE_NO_CALIBRATION`) |
| heat map of the area / geographic map | **image-space** heat map, relative visual concentration |
| confidence 87% | raw model score 0.87 |
| "0 people" for a failed frame | **unavailable** / `UNKNOWN` / `STALE` |
| alert / threshold exceeded | experimental; operational alerts disabled |
| waiting time | (do not claim — counts alone do not establish waiting time) |

## Quality-state wording

`UNKNOWN` and `STALE` must read as **missing evidence**, never as zero. Only a `VALID` fully observed zone may show a genuine `0`. `PARTIAL` shows counts for fully observed zones and "unavailable" for the rest.

## EN + VI pairing

Every user-facing string gets both languages, added **together** in `web/src/shared/i18n/translations.ts`. Never ship an English-only label. Apply the same term rules in Vietnamese — the linter checks both.

## Heat maps

Always labelled `IMAGE_SPACE` and described as relative visual concentration within the frame. Never geographic, never a measurement of people per square metre. `registration_valid: false` means projection and metric density are unavailable.

## Model status

The current profile is `EXPERIMENTAL_NO_APPROVAL`: no Vietnam-site or independently held-out performance is claimed, and operational alerts stay off. Don't write copy implying validated accuracy or approval.

## If the linter fires

Read the reported term and line, then **rewrite the claim** — don't bolt on a disclaimer phrase to sneak a wrong word past the check. If a legitimate phrase is genuinely blocked, ask the maintainer before editing `semantic_lint_config.json`.
