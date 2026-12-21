import { describe, expect, it } from "vitest";
import {
  ApiError,
  apiGet,
  fetchCommit,
  fetchCommitDiff,
  fetchCommits,
  fetchObject,
  fetchRepo,
  fetchTree,
} from "./client";
import { installFetchMock } from "../test/mockFetch";
import { errorNotARepo, errorNotFound, makeRepo } from "../test/fixtures";

/** Awaits a promise that is expected to reject, returning the rejection as ApiError. */
async function expectApiError(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (err) {
    expect(err).toBeInstanceOf(ApiError);
    return err as ApiError;
  }
  throw new Error("Expected the promise to reject with ApiError, but it resolved");
}

describe("API 请求 URL 与编码", () => {
  it("所有端点的 URL 编码与契约一致（相对 /api，无 host）", async () => {
    const mock = installFetchMock((url) => {
      const path = url.split("?")[0];
      if (url === "/api/repo") return { body: makeRepo() };
      if (path === "/api/commits") return { body: {} };
      if (path === "/api/commits/abc%2Fdef") return { body: {} };
      if (path === "/api/commits/abc%2Fdef/diff") return { body: {} };
      if (path === "/api/tree/feature%2Fgraph") return { body: {} };
      if (path === "/api/tree/HEAD") return { body: {} };
      if (path === "/api/objects/1234abcd") return { body: {} };
      return undefined;
    });

    const repo = await fetchRepo();
    expect(repo.name).toBe("mygit-from-scratch");
    await fetchCommits();
    await fetchCommits({ branch: "feature/graph", limit: 100 });
    await fetchCommit("abc/def");
    await fetchCommitDiff("abc/def", "docs/a b.md");
    await fetchTree("feature/graph", "docs/中文 dir");
    await fetchTree("HEAD", "");
    await fetchObject("1234abcd");

    expect(mock.urls()).toEqual([
      "/api/repo",
      "/api/commits",
      "/api/commits?branch=feature%2Fgraph&limit=100",
      "/api/commits/abc%2Fdef",
      "/api/commits/abc%2Fdef/diff?path=docs%2Fa%20b.md",
      "/api/tree/feature%2Fgraph?path=docs%2F%E4%B8%AD%E6%96%87%20dir",
      "/api/tree/HEAD",
      "/api/objects/1234abcd",
    ]);
    // 绝不写死 host/port
    for (const url of mock.urls()) {
      expect(url.startsWith("/api")).toBe(true);
      expect(url).not.toMatch(/^https?:/);
    }
  });

  it("path 中的 # 与 ? 被编码进 query，不会截断 URL", async () => {
    const mock = installFetchMock(() => ({ body: {} }));
    await fetchTree("HEAD", "weird#name?x=1");
    expect(mock.urls()[0]).toBe("/api/tree/HEAD?path=weird%23name%3Fx%3D1");
  });

  it("每个 API 请求都携带页面注入的 X-Mygit-Token，但持久化 URL 仍只有相对 /api", async () => {
    const mock = installFetchMock(() => ({ body: {} }));
    await fetchRepo();
    expect(mock.calls).toHaveLength(1);
    expect((mock.calls[0].init?.headers as Record<string, string>)["X-Mygit-Token"]).toBe(
      "test-api-token",
    );
    expect(mock.urls()).toEqual(["/api/repo"]);
  });

  it("Vite 开发页无注入 meta 时先向同源 /api/session 获取令牌", async () => {
    const meta = document.head.querySelector('meta[name="mygit-api-token"]');
    meta?.remove();
    const mock = installFetchMock((url) => {
      if (url === "/api/session") return { body: { token: "dev-session-token" } };
      if (url === "/api/repo") return { body: makeRepo() };
      return undefined;
    });
    try {
      const repo = await fetchRepo();
      expect(repo.name).toBe("mygit-from-scratch");
      expect(mock.urls()).toEqual(["/api/session", "/api/repo"]);
      expect((mock.calls[1].init?.headers as Record<string, string>)["X-Mygit-Token"]).toBe(
        "dev-session-token",
      );
    } finally {
      if (meta) document.head.appendChild(meta);
    }
  });

  it("limit 参数只接受数字并按 encodeURIComponent 输出；branch 省略时不带 branch", async () => {
    const mock = installFetchMock(() => ({ body: {} }));
    await fetchCommits({ limit: 50 });
    await fetchCommits({ branch: "HEAD" });
    await fetchCommits({ branch: "a b", limit: 7 });
    expect(mock.urls()).toEqual([
      "/api/commits?limit=50",
      "/api/commits?branch=HEAD",
      "/api/commits?branch=a%20b&limit=7",
    ]);
  });
});

describe("错误处理", () => {
  it("解析契约错误体为 ApiError 并保留 error.message 与 code", async () => {
    installFetchMock(() => ({ status: 404, body: errorNotFound }));
    const error = await expectApiError(fetchCommit("deadbeef"));
    expect(error.status).toBe(404);
    expect(error.code).toBe("not_found");
    expect(error.message).toBe("Commit 'deadbeef' not found");
    expect(error.isNotFound).toBe(true);
  });

  it("400 错误（limit 越界 / 非 Git 仓库）保留 message", async () => {
    installFetchMock((url) =>
      url === "/api/repo"
        ? { status: 400, body: errorNotARepo }
        : { status: 400, body: { error: { code: "invalid_request", message: "bad limit" } } },
    );
    const repoError = await expectApiError(fetchRepo());
    expect(repoError.code).toBe("not_a_git_repo");
    expect(repoError.message).toBe("'D:\\not-a-repo' is not a Git repository");
    const limitError = await expectApiError(fetchCommits({ limit: 999 }));
    expect(limitError.code).toBe("invalid_request");
    expect(limitError.message).toBe("bad limit");
  });

  it("非 JSON 错误响应给出中文兜底文案并保留 HTTP 状态", async () => {
    installFetchMock(() => ({ status: 502, text: "<html>Bad Gateway</html>" }));
    const error = await expectApiError(fetchRepo());
    expect(error.status).toBe(502);
    expect(error.code).toBe("invalid_response");
    expect(error.message).toContain("502");
  });

  it("非 JSON 的成功响应视为无效响应", async () => {
    installFetchMock(() => ({ status: 200, text: "not json" }));
    const error = await expectApiError(apiGet("/api/repo"));
    expect(error.code).toBe("invalid_response");
    expect(error.message).toContain("JSON");
  });

  it("网络错误给出可重试的兜底文案", async () => {
    globalThis.fetch = (() => Promise.reject(new TypeError("Failed to fetch"))) as unknown as typeof fetch;
    const error = await expectApiError(fetchRepo());
    expect(error.status).toBe(0);
    expect(error.code).toBe("network_error");
    expect(error.message).toContain("mygit web");
  });

  it("中止请求时抛出原始 AbortError（调用方静默忽略）", async () => {
    const controller = new AbortController();
    globalThis.fetch = ((_url: string, init?: RequestInit) =>
      new Promise((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          reject(new DOMException("Aborted", "AbortError"));
        });
      })) as unknown as typeof fetch;
    const pending = apiGet("/api/repo", { signal: controller.signal });
    controller.abort();
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
  });
});
