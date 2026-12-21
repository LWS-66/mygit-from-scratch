import "@testing-library/jest-dom/vitest";
import { afterEach, beforeEach, vi } from "vitest";
import { cleanup } from "@testing-library/react";

// jsdom does not implement scrollTo; the app scrolls to top on route changes.
if (typeof window !== "undefined") {
  window.scrollTo = (() => {}) as unknown as typeof window.scrollTo;
}

// Production index.html carries a per-server API token in this meta element.
// Tests use a fixed token; installFetchMock does not enforce the header.
if (typeof document !== "undefined" && !document.head.querySelector('meta[name="mygit-api-token"]')) {
  const meta = document.createElement("meta");
  meta.name = "mygit-api-token";
  meta.content = "test-api-token";
  document.head.appendChild(meta);
}

// Tests must never hit the network. Every test installs its own fetch mock
// (see `src/test/mockFetch.ts`); this default fails loudly if a request slips
// through, and is restored for each test by the helpers.
const originalFetch = globalThis.fetch;

beforeEach(() => {
  globalThis.fetch = vi.fn(() => {
    throw new Error(
      "Unexpected network request in tests: mock fetch via installFetchMock() before rendering.",
    );
  }) as unknown as typeof fetch;
});

afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
  vi.restoreAllMocks();
});
