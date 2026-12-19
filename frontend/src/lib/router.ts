/**
 * Minimal History API router (no external dependency).
 *
 * Routes (see docs/requirements.md §4.2):
 *   /                    → commit graph
 *   /commit/:hash        → commit detail + diff
 *   /tree/:rev[?path=..] → file tree + object browser
 *
 * Path parameters are percent-decoded here so downstream code always works
 * with the real value (e.g. a branch named `feature/graph` encoded as
 * `feature%2Fgraph`, or a Chinese commit path).
 */

export type Route =
  | { name: "graph" }
  | { name: "commit"; hash: string }
  | { name: "tree"; rev: string; path: string }
  | { name: "not_found"; pathname: string };

export interface ParsedLocation {
  pathname: string;
  search: string;
  hash: string;
  route: Route;
}

function safeDecode(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    // Malformed percent-encoding: keep the raw text rather than crashing.
    return value;
  }
}

/** Parses a `?path=` value. Returns "" for anything empty/missing. */
export function parsePathQuery(search: string): string {
  const raw = new URLSearchParams(search).get("path");
  return raw ? raw : "";
}

/**
 * Parses a full URL (pathname + search + hash) into a Route. Accepts either a
 * complete URL or a pathname-only string; an inline `?query` is honoured even
 * when `search` is omitted, so tests can pass just `"/tree/HEAD?path=x"`.
 */
export function parseLocation(pathname: string, search = "", hash = ""): ParsedLocation {
  let path = pathname;
  let inlineSearch = "";
  let inlineHash = "";
  const hashIndex = path.indexOf("#");
  if (hashIndex !== -1) {
    inlineHash = path.slice(hashIndex);
    path = path.slice(0, hashIndex);
  }
  const queryIndex = path.indexOf("?");
  if (queryIndex !== -1) {
    inlineSearch = path.slice(queryIndex);
    path = path.slice(0, queryIndex);
  }
  const rawPathname = path || "/";
  const rawSearch = search || inlineSearch;
  const cleanSearch = rawSearch && !rawSearch.startsWith("?") ? `?${rawSearch}` : rawSearch;
  const segments = rawPathname.split("/").filter((segment) => segment.length > 0);

  let route: Route;
  if (segments.length === 0) {
    route = { name: "graph" };
  } else if (segments[0] === "commit" && segments.length === 2) {
    route = { name: "commit", hash: safeDecode(segments[1]) };
  } else if (segments[0] === "tree" && segments.length === 2) {
    route = { name: "tree", rev: safeDecode(segments[1]), path: parsePathQuery(cleanSearch) };
  } else {
    route = { name: "not_found", pathname: rawPathname };
  }

  return { pathname: rawPathname, search: cleanSearch, hash: hash || inlineHash, route };
}

/** Builds `/commit/<hash>` with correct encoding. */
export function commitHref(hash: string): string {
  return `/commit/${encodeURIComponent(hash)}`;
}

/** Builds `/tree/<rev>` with an optional `?path=` directory. */
export function treeHref(rev: string, path = ""): string {
  const base = `/tree/${encodeURIComponent(rev)}`;
  return path ? `${base}?path=${encodeURIComponent(path)}` : base;
}

/** Builds a URL from a pathname + optional query record (values pre-encoded). */
export function buildHref(pathname: string, query: Record<string, string | null | undefined>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== null && value !== undefined && value !== "") {
      params.set(key, value);
    }
  }
  const qs = params.toString();
  return qs ? `${pathname}?${qs}` : pathname;
}

/**
 * Navigates using pushState/replaceState and notifies the router listeners.
 * Exported as a mutable binding so components can call it directly and tests
 * can spy on it if needed.
 */
export function navigate(to: string, options: { replace?: boolean } = {}): void {
  const url = new URL(to, window.location.origin);
  const target = `${url.pathname}${url.search}${url.hash}`;
  const current = `${window.location.pathname}${window.location.search}${window.location.hash}`;
  if (target === current) return;
  if (options.replace) {
    window.history.replaceState(null, "", target);
  } else {
    window.history.pushState(null, "", target);
  }
  window.dispatchEvent(new PopStateEvent("popstate"));
}
