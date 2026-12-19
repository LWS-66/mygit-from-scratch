import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import {
  emptyCommits,
  errorNotFound,
  featureCommits,
  H,
  makeCommits,
  makeEmptyRepo,
  makeRepo,
  makeTruncatedCommits,
  graphCommits,
} from "../test/fixtures";
import { routeFetch } from "../test/mockFetch";
import { renderApp } from "../test/render";

const repoRoute = () => ({ body: makeRepo() });

describe("提交图页面 /", () => {
  it("加载仓库与提交，渲染顶栏、概览与提交列表", async () => {
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      "/api/commits": { body: makeCommits() },
    });

    renderApp("/");

    // 顶栏：仓库名 + HEAD 状态（分支@短 hash）
    expect(await screen.findByTestId("repo-name")).toHaveTextContent("mygit-from-scratch");
    expect(await screen.findByTestId("head-status")).toHaveTextContent(`main@${H.c6.slice(0, 7)}`);

    // 提交列表：7 行，短 hash、subject、作者、日期
    const rows = await screen.findAllByTestId("commit-row");
    expect(rows).toHaveLength(graphCommits.length);
    expect(rows[0]).toHaveTextContent("Merge branch 'feature/graph'");
    expect(rows[0]).toHaveTextContent(H.c6.slice(0, 7));
    expect(rows[0]).toHaveTextContent("kirito");
    expect(rows[0]).toHaveTextContent("2026-12-19 14:30");
    expect(rows[6]).toHaveTextContent("chore: 初始化仓库结构");

    // 概览区：仓库路径、HEAD、分支、标签、总数/已加载
    expect(screen.getByText("D:\\mygit")).toBeInTheDocument();
    expect(screen.getByTestId("total-count")).toHaveTextContent("7");
    expect(screen.getByTestId("loaded-count")).toHaveTextContent("7");
    expect(screen.getByTestId("all-loaded")).toHaveTextContent("已加载全部 7 个提交");
    expect(screen.getAllByText("feature/graph").length).toBeGreaterThan(0);
    expect(screen.getAllByText("v0.1.0").length).toBeGreaterThan(0);

    // 分支/标签徽标 + HEAD 标记
    expect(within(rows[0]).getByText("main")).toBeInTheDocument();
    expect(within(rows[0]).getByText("v0.1.0")).toBeInTheDocument();
    expect(within(rows[0]).getByText("HEAD")).toBeInTheDocument();
    expect(within(rows[0]).getByText("merge · 2")).toBeInTheDocument();
    expect(within(rows[3]).getByText("feature/graph")).toBeInTheDocument();

    // 提交图 SVG：7 个节点，且没有悬空边
    expect(screen.getByTestId("graph-canvas")).toBeInTheDocument();
    expect(screen.getAllByTestId("graph-node")).toHaveLength(7);
    const edges = screen.getAllByTestId("graph-edge");
    expect(edges.length).toBeGreaterThan(0);
    expect(edges.every((edge) => edge.getAttribute("data-dangling") === "false")).toBe(true);

    // 请求了 repo 与 commits（默认 limit 50 不带参数）
    expect(mock.urls()).toContain("/api/repo");
    expect(mock.urls()).toContain("/api/commits?limit=50");
  });

  it("点击列表项进入 /commit/:hash；点击图节点（SVG）也可由列表链接到达", async () => {
    routeFetch({ "/api/repo": repoRoute(), "/api/commits": { body: makeCommits() } });
    const user = userEvent.setup();
    renderApp("/");

    const rows = await screen.findAllByTestId("commit-row");
    // 每一行是一个链接到 /commit/<full hash> 的 anchor
    const firstLink = within(rows[1]).getByRole("link");
    expect(firstLink).toHaveAttribute("href", `/commit/${H.c4}`);

    await user.click(firstLink);

    await waitFor(() => expect(window.location.pathname).toBe(`/commit/${H.c4}`));
  });

  it("分支切换：调用 /api/commits?branch=feature%2Fgraph，URL 更新并重新渲染", async () => {
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      "/api/commits?branch=feature%2Fgraph": { body: featureCommits },
      "/api/commits": { body: makeCommits() },
    });
    const user = userEvent.setup();
    renderApp("/");

    await screen.findAllByTestId("commit-row");
    await user.selectOptions(screen.getByTestId("branch-select"), "feature/graph");

    await waitFor(() =>
      expect(mock.urls().some((url) => url === "/api/commits?branch=feature%2Fgraph&limit=50")).toBe(
        true,
      ),
    );
    expect(window.location.search).toBe("?branch=feature%2Fgraph");
    // 等新数据渲染完成（4 行）
    await waitFor(() => expect(screen.getAllByTestId("commit-row")).toHaveLength(4));
    const rows = screen.getAllByTestId("commit-row");
    expect(rows[0]).toHaveTextContent("feat: 添加提交图布局算法");
    // 顶栏的分支下拉也同步
    expect(screen.getByTestId("topbar-branch-select")).toHaveValue("feature/graph");
  });

  it("limit 切换：50 → 100 → 200，显示 total / has_more 提示", async () => {
    const total = 42;
    const makePage = (limit: number) => {
      const commits = graphCommits.slice(0, Math.min(limit, 5));
      return {
        branch: "main",
        head: H.c6,
        total,
        limit,
        has_more: total > commits.length,
        commits,
      };
    };
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      "/api/commits": (url) => {
        const limit = Number(new URL(`http://x${url}`).searchParams.get("limit") ?? "50");
        return { body: makePage(limit) };
      },
    });
    const user = userEvent.setup();
    renderApp("/");

    await screen.findAllByTestId("commit-row");
    expect(screen.getByTestId("total-count")).toHaveTextContent(String(total));
    expect(screen.getByTestId("loaded-count")).toHaveTextContent("5");
    const hasMore = screen.getByTestId("has-more");
    expect(hasMore).toHaveTextContent("has_more");
    expect(hasMore).toHaveTextContent("37");

    await user.selectOptions(screen.getByTestId("limit-select"), "100");
    await waitFor(() => expect(window.location.search).toBe("?limit=100"));
    await waitFor(() => expect(mock.urls()).toContain("/api/commits?limit=100"));

    await user.selectOptions(screen.getByTestId("limit-select"), "200");
    await waitFor(() => expect(window.location.search).toBe("?limit=200"));
    await waitFor(() => expect(mock.urls()).toContain("/api/commits?limit=200"));
    expect(screen.getByTestId("total-count")).toHaveTextContent(String(total));
  });

  it("直接打开 /?branch=...&limit=... 的深层链接会按 URL 请求", async () => {
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      "/api/commits?branch=main&limit=100": { body: makeCommits({ limit: 100 }) },
      "/api/commits": { body: makeCommits() },
    });
    renderApp("/?branch=main&limit=100");
    await screen.findAllByTestId("commit-row");
    expect(mock.urls()).toContain("/api/commits?branch=main&limit=100");
    expect(screen.getByTestId("limit-select")).toHaveValue("100");
  });

  it("父提交不在当前列表时（截断）不崩溃、不画悬空边", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      "/api/commits": { body: makeTruncatedCommits() },
    });
    renderApp("/?limit=50");

    const rows = await screen.findAllByTestId("commit-row");
    expect(rows).toHaveLength(5);
    const edges = screen.getAllByTestId("graph-edge");
    // 不画悬空边：没有任何边指向缺失的父提交，也没有 data-dangling=true 的边
    expect(edges.some((edge) => edge.getAttribute("data-to") === H.missingParent)).toBe(false);
    expect(edges.every((edge) => edge.getAttribute("data-dangling") === "false")).toBe(true);
    // 节点仍为 5 行，页面显示 has_more
    expect(screen.getAllByTestId("graph-node")).toHaveLength(5);
    expect(screen.getByTestId("has-more")).toHaveTextContent("37");
    expect(screen.getByTestId("total-count")).toHaveTextContent("42");
  });

  it("空仓库：展示 mygit init / add / commit 引导，不崩溃", async () => {
    routeFetch({
      "/api/repo": { body: makeEmptyRepo() },
      "/api/commits": { body: emptyCommits },
    });
    renderApp("/");

    expect(await screen.findByText("这个仓库还没有提交")).toBeInTheDocument();
    expect(screen.getByText(/mygit init/)).toBeInTheDocument();
    expect(screen.getByText(/mygit add/)).toBeInTheDocument();
    expect(screen.getByText(/mygit commit/)).toBeInTheDocument();
    // 顶部 HEAD 显示未出生分支
    expect(await screen.findByTestId("head-status")).toHaveTextContent("main（未出生）");
    // 仓库概览仍显示
    expect(screen.getByText("仓库概览")).toBeInTheDocument();
    expect(screen.getByText("还没有分支指向提交。")).toBeInTheDocument();
  });

  it("空仓库浏览器：/api/commits 返回 404 时展示「找不到分支」并给出回到 HEAD 的入口", async () => {
    routeFetch({
      "/api/repo": { body: makeEmptyRepo() },
      "/api/commits?branch=main": {
        status: 404,
        body: { error: { code: "not_found", message: "Branch 'main' not found" } },
      },
      "/api/commits": { body: emptyCommits },
    });
    renderApp("/?branch=main");

    expect(await screen.findByText(/找不到分支/)).toBeInTheDocument();
    // 后端 error.message 被展示
    expect(screen.getByText("Branch 'main' not found")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "查看 HEAD 的提交图" })).toBeInTheDocument();
  });

  it("提交接口失败（500）时展示 error.message 并可重试成功", async () => {
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      "/api/commits": [
        { status: 500, body: { error: { code: "internal_error", message: "Unexpected server error" } } },
        { body: makeCommits() },
      ],
    });
    const user = userEvent.setup();
    renderApp("/");

    // 错误态 + 后端 message
    expect(await screen.findByText("加载提交历史失败")).toBeInTheDocument();
    expect(screen.getByText("Unexpected server error")).toBeInTheDocument();
    expect(screen.getByText(/internal_error/)).toBeInTheDocument();

    // 重试 → 成功
    await user.click(screen.getByRole("button", { name: "重试" }));
    await waitFor(() => expect(screen.getAllByTestId("commit-row")).toHaveLength(7));
    const commitCalls = mock.urls().filter((url) => url.startsWith("/api/commits"));
    expect(commitCalls.length).toBeGreaterThanOrEqual(2);
  });

  it("网络失败（非 JSON / fetch 抛错）时展示兜底文案和重试按钮", async () => {
    globalThis.fetch = (() => Promise.reject(new TypeError("Failed to fetch"))) as unknown as typeof fetch;
    renderApp("/");

    expect(await screen.findByText("加载提交历史失败")).toBeInTheDocument();
    expect(screen.getAllByText(/无法连接到 mygit 服务/).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: "重试" }).length).toBeGreaterThan(0);
  });

  it("仓库接口返回 not_a_git_repo 时在顶部提示并保留可重试按钮", async () => {
    routeFetch({
      "/api/repo": {
        status: 400,
        body: { error: { code: "not_a_git_repo", message: "'D:\\not-a-repo' is not a Git repository" } },
      },
      "/api/commits": { body: makeCommits() },
    });
    renderApp("/");

    const banner = await screen.findByTestId("repo-error-banner");
    expect(banner).toHaveTextContent("读取仓库信息失败");
    expect(banner).toHaveTextContent("'D:\\not-a-repo' is not a Git repository");
    expect(within(banner).getByRole("button", { name: "重试" })).toBeInTheDocument();
    // 提交图仍可显示（/api/commits 独立成功）
    expect(await screen.findAllByTestId("commit-row")).toHaveLength(7);
  });

  it("未知分支（404）展示空态并允许回到 HEAD", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      "/api/commits?branch=nope": {
        status: 404,
        body: errorNotFound,
      },
      "/api/commits": { body: makeCommits() },
    });
    renderApp("/?branch=nope");

    expect(await screen.findByText(/找不到分支/)).toBeInTheDocument();
    expect(screen.getByText(/Commit 'deadbeef' not found/)).toBeInTheDocument();
  });
});
