import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import {
  featureCommits,
  H,
  makeCommitDetail,
  makeCommits,
  makeDiff,
  makeEmptyRepo,
  makeModifiedDiff,
  makeRepo,
  treeRoot,
} from "./test/fixtures";
import { routeFetch } from "./test/mockFetch";
import { renderApp } from "./test/render";
import { emptyCommits } from "./test/fixtures";

const diffUrl = (hash: string, path: string) =>
  `/api/commits/${encodeURIComponent(hash)}/diff?path=${encodeURIComponent(path)}`;

describe("App 外壳：顶栏、导航、路由与可访问性", () => {
  it("顶栏：mygit 品牌、仓库名、HEAD 状态（分支@短 hash）、导航与分支下拉", async () => {
    routeFetch({
      "/api/repo": { body: makeRepo() },
      "/api/commits": { body: makeCommits() },
    });
    renderApp("/");

    // 品牌（aria-label）与仓库名
    expect(await screen.findByLabelText("mygit")).toBeInTheDocument();
    expect(screen.getByTestId("repo-name")).toHaveTextContent("mygit-from-scratch");
    // HEAD 状态 branch@short
    expect(screen.getByTestId("head-status")).toHaveTextContent(`main@${H.c6.slice(0, 7)}`);

    // 导航：提交图 / 文件树，均带 href
    const nav = screen.getByRole("navigation", { name: "主导航" });
    const graphLink = within(nav).getByRole("link", { name: /提交图/ });
    const treeLink = within(nav).getByRole("link", { name: /文件树/ });
    expect(graphLink).toHaveAttribute("href", "/");
    expect(graphLink).toHaveAttribute("aria-current", "page");
    expect(treeLink).toHaveAttribute("href", "/tree/main");

    // 顶栏分支下拉列出分支并标出 HEAD
    const select = screen.getByTestId("topbar-branch-select") as HTMLSelectElement;
    expect(select.value).toBe("main");
    const labels = Array.from(select.options).map((option) => option.textContent);
    expect(labels).toContain("main（HEAD）");
    expect(labels).toContain("feature/graph");
  });

  it("detached HEAD：顶栏显示 detached @ 短 hash，概览显示 detached 徽标", async () => {
    const detachedRepo = makeRepo({
      head: { branch: null, commit: H.c4, detached: true, unborn: false },
    });
    routeFetch({
      "/api/repo": { body: detachedRepo },
      "/api/commits": {
        body: makeCommits({ branch: null, head: H.c4 }),
      },
    });
    renderApp("/");

    expect(await screen.findByTestId("head-status")).toHaveTextContent(`detached @ ${H.c4.slice(0, 7)}`);
    expect(screen.getByText("detached")).toBeInTheDocument();
  });

  it("顶栏分支下拉切换：在提交图页切换为 ?branch=feature%2Fgraph 并重新请求", async () => {
    const mock = routeFetch({
      "/api/repo": { body: makeRepo() },
      "/api/commits?branch=feature%2Fgraph": { body: featureCommits },
      "/api/commits": { body: makeCommits() },
    });
    const user = userEvent.setup();
    renderApp("/");

    await screen.findAllByTestId("commit-row");
    await user.selectOptions(screen.getByTestId("topbar-branch-select"), "feature/graph");

    await waitFor(() => expect(window.location.search).toBe("?branch=feature%2Fgraph"));
    await waitFor(() =>
      expect(mock.urls()).toContain("/api/commits?branch=feature%2Fgraph&limit=50"),
    );
    await waitFor(() => expect(screen.getAllByTestId("commit-row")).toHaveLength(4));
  });

  it("顶栏分支下拉在文件树页切换分支：导航到 /tree/<branch>", async () => {
    const mock = routeFetch({
      "/api/repo": { body: makeRepo() },
      "/api/tree/main": { body: treeRoot },
      "/api/tree/feature%2Fgraph": { body: { ...treeRoot, rev: H.c5 } },
    });
    const user = userEvent.setup();
    renderApp("/tree/main");

    await screen.findByTestId("tree-row-docs");
    await user.selectOptions(screen.getByTestId("topbar-branch-select"), "feature/graph");

    await waitFor(() => expect(window.location.pathname).toBe("/tree/feature%2Fgraph"));
    await waitFor(() => expect(mock.urls()).toContain("/api/tree/feature%2Fgraph"));
  });

  it("导航：点击顶栏「文件树」从提交图进入 /tree/<branch>，顶栏「提交图」返回 /", async () => {
    routeFetch({
      "/api/repo": { body: makeRepo() },
      "/api/commits": { body: makeCommits() },
      "/api/tree/main": { body: treeRoot },
    });
    const user = userEvent.setup();
    renderApp("/");

    await screen.findAllByTestId("commit-row");
    const nav = screen.getByRole("navigation", { name: "主导航" });
    await user.click(within(nav).getByRole("link", { name: /文件树/ }));
    await waitFor(() => expect(window.location.pathname).toBe("/tree/main"));
    await screen.findByTestId("tree-row-docs");

    await user.click(within(nav).getByRole("link", { name: /提交图/ }));
    await waitFor(() => expect(window.location.pathname).toBe("/"));
    await screen.findAllByTestId("commit-row");
  });

  it("路由：/commit/<hash> 刷新直达可用（History 路由 + 真实 href）", async () => {
    routeFetch({
      "/api/repo": { body: makeRepo() },
      [`/api/commits/${H.c4}`]: { body: makeCommitDetail() },
      [diffUrl(H.c4, "README.md")]: { body: makeModifiedDiff() },
      [diffUrl(H.c4, "docs/internals.md")]: { body: makeDiff() },
    });
    renderApp(`/commit/${H.c4}`);

    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("docs: 补充 Git 内部原理说明");
    expect(document.title).toContain("提交");
  });

  it("路由：/tree/HEAD?path=docs 刷新直达可用", async () => {
    routeFetch({
      "/api/repo": { body: makeRepo() },
      "/api/tree/HEAD?path=docs": {
        body: {
          rev: H.c6,
          path: "docs",
          hash: "5a4b3c2d1e0f9a8b7c6d5e4f3a2b1c0d9e8f7a6b",
          entries: [
            {
              name: "internals.md",
              path: "docs/internals.md",
              type: "blob",
              mode: "100644",
              hash: "b2c3d4e5f60718293a4b5c6d7e8f901234567890",
              short: "b2c3d4e",
              size: 1024,
            },
          ],
        },
      },
    });
    renderApp("/tree/HEAD?path=docs");

    expect(await screen.findByTestId("tree-row-internals.md")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("docs");
  });

  it("浏览器后退/前进：在提交图 ←→ 提交详情之间切换，URL 与页面同步", async () => {
    routeFetch({
      "/api/repo": { body: makeRepo() },
      "/api/commits": { body: makeCommits() },
      [`/api/commits/${H.c4}`]: { body: makeCommitDetail() },
      [diffUrl(H.c4, "README.md")]: { body: makeModifiedDiff() },
      [diffUrl(H.c4, "docs/internals.md")]: { body: makeDiff() },
    });
    const user = userEvent.setup();
    renderApp("/");

    const rows = await screen.findAllByTestId("commit-row");
    await user.click(within(rows[1]).getByRole("link"));
    await waitFor(() => expect(window.location.pathname).toBe(`/commit/${H.c4}`));
    await screen.findByTestId("full-hash");

    window.history.back();
    await waitFor(() => expect(window.location.pathname).toBe("/"));
    await screen.findAllByTestId("commit-row");

    window.history.forward();
    await waitFor(() => expect(window.location.pathname).toBe(`/commit/${H.c4}`));
    await screen.findByTestId("full-hash");
  });

  it("未知路径展示 404 页面并可返回提交图", async () => {
    routeFetch({ "/api/repo": { body: makeRepo() } });
    renderApp("/nope/xyz");

    expect(await screen.findByText("页面不存在")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "返回提交图" })).toHaveAttribute("href", "/");
  });

  it("空仓库顶栏：HEAD 显示「未出生」，分支下拉禁用，导航文件树指向 /tree/HEAD", async () => {
    routeFetch({
      "/api/repo": { body: makeEmptyRepo() },
      "/api/commits": { body: emptyCommits },
    });
    renderApp("/");

    expect(await screen.findByTestId("head-status")).toHaveTextContent("main（未出生）");
    expect(screen.getByTestId("topbar-branch-select")).toBeDisabled();
    const nav = screen.getByRole("navigation", { name: "主导航" });
    expect(within(nav).getByRole("link", { name: /文件树/ })).toHaveAttribute("href", "/tree/HEAD");
  });

  it("可访问性：跳过链接、图标按钮有 aria-label、语义化 landmark", async () => {
    routeFetch({
      "/api/repo": { body: makeRepo() },
      "/api/commits": { body: makeCommits() },
    });
    renderApp("/");

    await screen.findAllByTestId("commit-row");
    // 跳过链接
    expect(screen.getByRole("link", { name: "跳到主要内容" })).toHaveAttribute("href", "#main-content");
    // landmark
    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(screen.getByRole("main")).toBeInTheDocument();
    expect(screen.getByRole("contentinfo")).toBeInTheDocument();
    // 图标按钮/控件有可访问名称
    expect(screen.getByRole("combobox", { name: "选择分支" })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "提交数量上限" })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "切换分支" })).toBeInTheDocument();
    // 提交图 SVG 有可访问名称（canvas 位于 aria-hidden 的装饰容器内）
    expect(screen.getByTestId("graph-canvas")).toHaveAttribute(
      "aria-label",
      expect.stringMatching(/提交图：7 个提交/),
    );
  });
});
