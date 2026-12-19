import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../api/client";

export interface ApiState<T> {
  /** `idle` before the first load resolves (or when `enabled` is false). */
  status: "idle" | "loading" | "success" | "error";
  data: T | null;
  error: ApiError | null;
  /** Increments on every successful load or failed attempt. */
  reload: () => void;
  /** Replace the data locally (optimistic/derived updates). */
  setData: (updater: T | ((previous: T | null) => T | null)) => void;
}

function toApiError(err: unknown): ApiError {
  if (err instanceof ApiError) return err;
  const message = err instanceof Error ? err.message : String(err);
  return new ApiError(message || "请求失败，请稍后重试。", 0, "network_error");
}

/**
 * Tiny data-fetching hook for one API resource.
 *
 * - Re-runs when `key` changes (callers encode every request input into `key`).
 * - Aborts the in-flight request when the key changes or the component
 *   unmounts; aborted requests are silently ignored.
 * - Keeps the previous data visible while reloading only if the key did not
 *   change (a manual retry), otherwise clears it so stale data from another
 *   resource never flashes.
 */
export function useApi<T>(
  key: string | null,
  fetcher: (signal: AbortSignal) => Promise<T>,
): ApiState<T> {
  const [status, setStatus] = useState<ApiState<T>["status"]>(key === null ? "idle" : "loading");
  const [data, setDataState] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [attempt, setAttempt] = useState(0);
  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;
  const lastKeyRef = useRef<string | null>(key);
  const requestIdRef = useRef(0);

  useEffect(() => {
    if (key === null) {
      setStatus("idle");
      setError(null);
      lastKeyRef.current = null;
      return;
    }
    const keyChanged = lastKeyRef.current !== key;
    lastKeyRef.current = key;
    const requestId = requestIdRef.current + 1;
    requestIdRef.current = requestId;
    const controller = new AbortController();

    if (keyChanged) {
      setDataState(null);
    }
    setStatus("loading");
    setError(null);

    fetcherRef.current(controller.signal).then(
      (result) => {
        if (requestId !== requestIdRef.current) return;
        setDataState(result);
        setStatus("success");
      },
      (err: unknown) => {
        if (requestId !== requestIdRef.current) return;
        if (controller.signal.aborted) return;
        setError(toApiError(err));
        setStatus("error");
      },
    );

    return () => {
      controller.abort();
    };
  }, [key, attempt]);

  const reload = useCallback(() => {
    setAttempt((value) => value + 1);
  }, []);

  const setData = useCallback((updater: T | ((previous: T | null) => T | null)) => {
    setDataState((previous) =>
      typeof updater === "function"
        ? (updater as (previous: T | null) => T | null)(previous)
        : updater,
    );
  }, []);

  return { status, data, error, reload, setData };
}
