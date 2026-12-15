/**
 * Authenticated fetch wrapper.
 *
 * Every call to the CrowdSight API must carry the operator's bearer token.
 * Using raw `fetch` bypasses authentication and will start failing with 401
 * once the server enforces it, so always go through `authFetch` (or
 * `apiClient`) rather than calling `fetch` directly.
 */
import { useAuthStore } from '@/shared/state/authStore';

/** Read the current token without subscribing a React component to the store. */
export function getAuthToken(): string | null {
  return useAuthStore.getState().token;
}

/**
 * `fetch`, with the Authorization header attached.
 *
 * A 401 clears local credentials so the UI falls back to the login prompt
 * instead of silently rendering empty data as if the session were simply
 * empty - missing evidence must never look like an observed zero.
 */
export async function authFetch(
  input: RequestInfo | URL,
  init: RequestInit = {}
): Promise<Response> {
  const token = getAuthToken();
  const headers = new Headers(init.headers ?? {});
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const response = await fetch(input, { ...init, headers });

  if (response.status === 401) {
    // Token is absent, expired, or invalid: drop it so the app re-authenticates.
    useAuthStore.getState().logout();
  }

  return response;
}
