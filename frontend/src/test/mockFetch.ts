import { vi } from "vitest";

export interface MockResponse {
  status?: number;
  /** JSON-serialisable body; passed through `JSON.stringify`. */
  body?: unknown;
  /** Raw text body (takes precedence over `body`), e.g. for non-JSON responses. */
  text?: string;
}

export type MockHandler = (url: string, init?: RequestInit) => MockResponse | Promise<MockResponse> | undefined;

export interface FetchCall {
  url: string;
  init?: RequestInit;
}

export interface FetchMock {
  /** All requested URLs in order. */
  calls: FetchCall[];
  /** Convenience: just the URLs. */
  urls: () => string[];
  /** Install a new handler (replaces the previous one). */
  setHandler: (handler: MockHandler) => void;
  /** Restore the original fetch. */
  restore: () => void;
}

function jsonResponse(status: number, body: unknown): Response {
  const text = JSON.stringify(body);
  return new Response(text, {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
}

/**
 * Installs a `fetch` mock for the duration of a test. The handler receives the
 * requested URL (relative, e.g. `/api/repo`), returns `{status, body}` for a
 * JSON response or `undefined` to fall through to a 404 not_found error.
 *
 * NOTE: the mock is installed synchronously in the test body (not in a
 * beforeEach hook) so it is active before `render()` runs.
 */
export function installFetchMock(handler: MockHandler): FetchMock {
  const calls: FetchCall[] = [];
  let current = handler;
  const setHandler = (next: MockHandler) => {
    current = next;
  };

  const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    calls.push({ url, init });
    const result = await current(url, init);
    if (!result) {
      return jsonResponse(404, { error: { code: "not_found", message: `No mock for ${url}` } });
    }
    const status = result.status ?? 200;
    if (result.text !== undefined) {
      return new Response(result.text, {
        status,
        headers: { "Content-Type": "text/plain; charset=utf-8" },
      });
    }
    return jsonResponse(status, result.body);
  });

  globalThis.fetch = mock as unknown as typeof fetch;

  return {
    calls,
    urls: () => calls.map((call) => call.url),
    setHandler,
    restore: () => {
      globalThis.fetch = originalFetch;
    },
  };
}

const originalFetch = globalThis.fetch;

/** URL without the query string. */
export function pathOf(url: string): string {
  return url.split("?")[0];
}

/**
 * True when `key` (a "path?a=b&c=d" route) matches `url`: same pathname and
 * every query parameter of the key is present in the URL with the same value.
 * Extra query parameters on the URL are allowed (e.g. the viewer adds
 * `&limit=50` on top of `?branch=...`).
 */
function matchFull(url: string, key: string): boolean {
  if (url === key) return true;
  const keyQuery = key.slice(key.indexOf("?") + 1);
  if (!keyQuery) return false;
  if (pathOf(url) !== pathOf(key)) return false;
  const urlParams = new URLSearchParams(url.slice(url.indexOf("?") + 1));
  const keyParams = new URLSearchParams(keyQuery);
  for (const [name, value] of keyParams.entries()) {
    if (urlParams.get(name) !== value) return false;
  }
  return true;
}

/**
 * Routes exact paths (`path?query` prefix or exact pathname) to responses.
 * Matching order: exact full URL (incl. query) → exact path → dynamic
 * `RegExp` keys. A value may be an array of responses consumed in order
 * (the last one repeats), or a function of the URL.
 */
export function routeFetch(
  routes: Record<string, MockResponse | MockResponse[] | ((url: string) => MockResponse)>,
): FetchMock {
  const counters = new Map<string, number>();
  const keys = Object.keys(routes);
  return installFetchMock((url) => {
    const path = pathOf(url);
    let match: string | undefined;
    // 1. exact URL with query (e.g. "/api/commits?branch=main") — most specific
    if (keys.includes(url)) match = url;
    // 2. `path?query` keys matched as a full query (exact order/values) or prefix
    if (!match) {
      match = keys
        .filter((key) => key.includes("?"))
        .sort((a, b) => b.length - a.length)
        .find((key) => matchFull(url, key));
    }
    // 3. exact pathname (e.g. "/api/repo", "/api/commits")
    if (!match && keys.includes(path)) match = path;
    // 4. dynamic regexp keys ("~<source>" -> new RegExp(source))
    if (!match) {
      match = keys
        .filter((key) => key.startsWith("~"))
        .sort((a, b) => b.length - a.length)
        .find((key) => new RegExp(key.slice(1)).test(url));
    }
    if (!match) return undefined;
    const entry = routes[match];
    if (typeof entry === "function") return entry(url);
    if (Array.isArray(entry)) {
      const index = counters.get(match) ?? 0;
      counters.set(match, index + 1);
      return entry[Math.min(index, entry.length - 1)];
    }
    return entry;
  });
}
