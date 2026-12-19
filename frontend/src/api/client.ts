import type {
  CommitDetail,
  CommitDiffResponse,
  CommitsResponse,
  ErrorCode,
  ErrorResponse,
  ObjectResponse,
  RepoInfo,
  TreeResponse,
} from "./types";

/**
 * Error thrown for every failed API call.
 *
 * - `status` is the HTTP status when a response was received (0 for network
 *   failures or non-JSON responses that could not be parsed).
 * - `code` is the machine-readable `error.code` from the contract when the
 *   server sent a well-formed error body, otherwise a local fallback code.
 * - `message` is always safe to display: for contract errors it is the
 *   server's `error.message`; otherwise a Chinese fallback.
 */
export class ApiError extends Error {
  readonly status: number;
  readonly code: ErrorCode | "network_error" | "invalid_response";
  readonly detail?: string;

  constructor(
    message: string,
    status: number,
    code: ErrorCode | "network_error" | "invalid_response",
    detail?: string,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
  }

  /** True for 404 or an explicit `not_found` error code. */
  get isNotFound(): boolean {
    return this.status === 404 || this.code === "not_found";
  }
}

export function isApiError(value: unknown): value is ApiError {
  return value instanceof ApiError;
}

function isErrorResponse(value: unknown): value is ErrorResponse {
  if (typeof value !== "object" || value === null) return false;
  const maybe = (value as { error?: unknown }).error;
  if (typeof maybe !== "object" || maybe === null) return false;
  const err = maybe as { code?: unknown; message?: unknown };
  return typeof err.code === "string" && typeof err.message === "string";
}

/** Returns `error.message` for a contract-shaped error body, else null. */
export function extractErrorMessage(body: unknown): string | null {
  return isErrorResponse(body) ? body.error.message : null;
}

export function extractErrorCode(body: unknown): ErrorCode | null {
  return isErrorResponse(body) ? body.error.code : null;
}

export interface RequestOptions {
  signal?: AbortSignal;
}

/**
 * Low-level GET against the mygit API.
 *
 * Always uses a relative `/api` URL so the bundle never hard-codes a host or
 * port. Resolves with parsed JSON for 2xx responses; throws `ApiError` for
 * everything else (contract error body, non-JSON error, network failure,
 * aborted request).
 */
export async function apiGet<T>(url: string, options: RequestOptions = {}): Promise<T> {
  const { signal } = options;
  let response: Response;
  try {
    response = await fetch(url, {
      method: "GET",
      headers: { Accept: "application/json" },
      signal,
    });
  } catch (err) {
    if (signal?.aborted || (err instanceof DOMException && err.name === "AbortError")) {
      throw err; // Let callers ignore intentional aborts.
    }
    throw new ApiError(
      "无法连接到 mygit 服务，请确认 mygit web 正在运行后重试。",
      0,
      "network_error",
    );
  }

  let body: unknown = undefined;
  let parsed = false;
  try {
    body = await response.json();
    parsed = true;
  } catch {
    parsed = false;
  }

  if (response.ok) {
    if (!parsed) {
      throw new ApiError(
        "服务端返回了无法解析的响应（不是有效的 JSON）。",
        response.status,
        "invalid_response",
      );
    }
    return body as T;
  }

  const message = extractErrorMessage(body);
  const code = extractErrorCode(body);
  if (message !== null && code !== null) {
    const detail =
      typeof (body as ErrorResponse).error.detail === "string"
        ? (body as ErrorResponse).error.detail
        : undefined;
    throw new ApiError(message, response.status, code, detail);
  }
  // Non-JSON or malformed error body: fall back to generic copy while keeping
  // the HTTP status so callers can still special-case 404.
  const fallback =
    response.status >= 500
      ? `服务端出错（HTTP ${response.status}），请稍后重试。`
      : `请求失败（HTTP ${response.status}）。`;
  throw new ApiError(fallback, response.status, "invalid_response");
}

// ---------------------------------------------------------------------------
// Endpoint helpers. Every dynamic value is passed through `encodeURIComponent`
// exactly as the contract demands (paths may contain Chinese, spaces, #, ?;
// branch names may contain `/`; revs may be HEAD / branch / tag / hash).
// ---------------------------------------------------------------------------

/** `GET /api/repo` */
export function fetchRepo(options?: RequestOptions): Promise<RepoInfo> {
  return apiGet<RepoInfo>("/api/repo", options);
}

export interface CommitsQuery {
  /** Branch / HEAD / tag / hash; omit or empty to use the current HEAD. */
  branch?: string | null;
  /** 1..200; server default 50. */
  limit?: number;
}

/** `GET /api/commits?branch=<branch>&limit=<limit>` */
export function fetchCommits(
  query: CommitsQuery = {},
  options?: RequestOptions,
): Promise<CommitsResponse> {
  const params: string[] = [];
  if (query.branch) {
    params.push(`branch=${encodeURIComponent(query.branch)}`);
  }
  if (typeof query.limit === "number" && Number.isFinite(query.limit)) {
    params.push(`limit=${encodeURIComponent(String(query.limit))}`);
  }
  const qs = params.length > 0 ? `?${params.join("&")}` : "";
  return apiGet<CommitsResponse>(`/api/commits${qs}`, options);
}

/** `GET /api/commits/{rev}` */
export function fetchCommit(rev: string, options?: RequestOptions): Promise<CommitDetail> {
  return apiGet<CommitDetail>(`/api/commits/${encodeURIComponent(rev)}`, options);
}

/** `GET /api/commits/{rev}/diff?path=<path>` */
export function fetchCommitDiff(
  rev: string,
  path: string,
  options?: RequestOptions,
): Promise<CommitDiffResponse> {
  return apiGet<CommitDiffResponse>(
    `/api/commits/${encodeURIComponent(rev)}/diff?path=${encodeURIComponent(path)}`,
    options,
  );
}

/** `GET /api/tree/{rev}?path=<dir>` (path omitted/empty → repository root) */
export function fetchTree(
  rev: string,
  path: string,
  options?: RequestOptions,
): Promise<TreeResponse> {
  const qs = path ? `?path=${encodeURIComponent(path)}` : "";
  return apiGet<TreeResponse>(`/api/tree/${encodeURIComponent(rev)}${qs}`, options);
}

/** `GET /api/objects/{hash}` */
export function fetchObject(
  hash: string,
  options?: RequestOptions,
): Promise<ObjectResponse> {
  return apiGet<ObjectResponse>(`/api/objects/${encodeURIComponent(hash)}`, options);
}

/** `GET /api/health` */
export function fetchHealth(options?: RequestOptions): Promise<unknown> {
  return apiGet<unknown>("/api/health", options);
}
