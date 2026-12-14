---
name: frontend-testing
description: Use when writing or fixing Vitest / React Testing Library tests in web/src. Covers test-setup.ts polyfills, mocking the openapi-fetch API client and Zustand stores, the i18n wrapper, and asserting on unavailable/error states.
---

# Frontend testing (Vitest + RTL)

Tests live **next to the feature**: `web/src/features/zones/ZoneEditor.test.tsx`. Config is in `web/vite.config.ts` (`test.environment: 'jsdom'`, `globals: true`, `setupFiles: ['./src/test-setup.ts']`). Alias `@/` -> `src/`.

```bash
cd web
pnpm test                        # vitest run
pnpm vitest run src/features/zones/ZoneEditor.test.tsx    # one file
pnpm run check                   # tsc --noEmit && vitest run  <- the gate
```

## What `src/test-setup.ts` already handles

Don't re-polyfill these:

- `@testing-library/jest-dom` matchers (`toBeInTheDocument`, ...).
- `ResizeObserver` stub (needed by canvas/overlay components).
- `HTMLMediaElement.play/pause/load` as `vi.fn()` — the video player works in jsdom.
- `global.fetch` wrapper that rewrites relative `/api/...` URLs and **falls back to `200 []`** on network error.

> That fetch fallback means an unmocked request looks like an empty success, not a failure. To test an **error** state you must mock explicitly — see below.

## Preferred: test presentational components by props

Most components take data as props, so no mocking is needed. This is the cheapest and most stable style (see `ModelStatusPage.test.tsx`):

```tsx
import { render, screen } from '@testing-library/react';
import { describe, it, expect } from 'vitest';
import { ModelStatusPage } from './ModelStatusPage';

it('keeps operational alerts locked', () => {
  render(<ModelStatusPage applicabilityStatus="EXPERIMENTAL_NO_APPROVAL" operationalAlertsAllowed={false} /* ... */ />);
  expect(screen.getByText('KHÓA (FAIL-CLOSED)')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Bật cảnh báo/i })).not.toBeInTheDocument();
});
```

Assert the **absence** of dangerous affordances with `queryBy...` + `not.toBeInTheDocument()`.

## Mocking the API client

`web/src/shared/api/client.ts` wraps `openapi-fetch`. Mock the module, not `fetch`:

```tsx
vi.mock('@/shared/api/client', () => ({
  apiClient: {
    GET: vi.fn().mockResolvedValue({ data: undefined, error: { detail: 'unavailable' } }),
    POST: vi.fn().mockResolvedValue({ data: { job_id: 'j1' }, error: undefined }),
  },
}));
```

`openapi-fetch` resolves to `{ data, error }` — it does **not** throw. Return `error` to exercise failure UI. Put `vi.mock` at module top level and `vi.clearAllMocks()` in `beforeEach`.

## React Query

Wrap in a fresh client per test with retries off, or loading states hang:

```tsx
const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
render(<QueryClientProvider client={qc}><Thing /></QueryClientProvider>);
```

## Zustand stores

Reset between tests so state doesn't leak:

```tsx
beforeEach(() => { useSessionStore.setState(useSessionStore.getInitialState()); });
// or seed directly:
useSessionStore.setState({ selectedSessionId: 's1' });
```

To mock a whole store: `vi.mock('@/shared/state/sessionStore', () => ({ useSessionStore: () => ({ ... }) }))`.

## i18n wrapper

UI copy is EN + VI. Components using translations need the provider (see `src/shared/i18n/LanguageContext.test.tsx`):

```tsx
render(<LanguageProvider><Thing /></LanguageProvider>);
```

Existing tests often assert the Vietnamese string. Prefer a regex with `/i`, or query by role/test-id, so a copy tweak in one language doesn't break the test.

## Priority: unavailable and error states

These carry the product's safety guarantees, so test them first:

- `UNKNOWN` / `STALE` render as **unavailable**, never as `0`.
- `PARTIAL` shows counts only for fully observed zones; others render unavailable.
- Density / people-per-m² stays unavailable without calibration.
- Heat map is labelled `IMAGE_SPACE`, never geographic.
- Raw scores are hidden or labelled "raw model score", never a percentage.
- Operational alerts stay suppressed while the model is `EXPERIMENTAL_NO_APPROVAL`.
- API error -> visible, actionable message; no silent empty state.
- RBAC: a viewer does not see admin-only controls.

## Async

```tsx
expect(await screen.findByText(/unavailable/i)).toBeInTheDocument();   // findBy = built-in wait
await waitFor(() => expect(apiClient.POST).toHaveBeenCalledOnce());
await userEvent.click(screen.getByRole('button', { name: /next/i }));  // await every interaction
```

## Never

- Hand-edit `src/contracts/api.ts` (generated) — run `pnpm codegen:api`.
- Add an English-only string; add the VI pair in `src/shared/i18n/translations.ts`.
- Hit a real network or backend from a test.
