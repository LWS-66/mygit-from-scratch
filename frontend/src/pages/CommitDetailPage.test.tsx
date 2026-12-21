import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import {
  H,
  makeCommitDetail,
  makeDiff,
  makeMixedCommitDetail,
  makeModeChangeCommitDetail,
  makeModeOnlyDiff,
  makeModifiedDiff,
  makeNoeolDiff,
  makeRepo,
} from "../test/fixtures";
import { routeFetch } from "../test/mockFetch";
import { renderApp } from "../test/render";

const repoRoute = () => ({ body: makeRepo() });

/** Path helper: the diff endpoint URL for a given commit + path. */
const diffUrl = (hash: string, path: string) =>
  `/api/commits/${encodeURIComponent(hash)}/diff?path=${encodeURIComponent(path)}`;

describe("提交详情页 /commit/:hash", () => {
  it("渲染头部信息：subject、完整 message、作者/邮箱、时间、完整 hash、refs、树入口", async () => {
    const detail = makeCommitDetail({
      refs: [{ type: "branch", name: "main" }],
      parents: [H.c3],
    });
    routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/${H.c4}`]: { body: detail },
      [diffUrl(H.c4, "README.md")]: { body: makeModifiedDiff() },
      [diffUrl(H.c4, "docs/internals.md")]: { body: makeDiff() },
    });

    renderApp(`/commit/${H.c4}`);

    expect(await screen.findByRole("heading", { level: 1, name: "docs: 补充 Git 内部原理说明" })).toBeInTheDocument();
    // 完整 message（多行）保留正文
    expect(screen.getByTestId("commit-message")).toHaveTextContent("补全对象模型、引用与暂存区的图解。");
    // 完整 hash
    expect(screen.getByTestId("full-hash")).toHaveTextContent(H.c4);
    // 作者 / 邮箱 / 时间（本地时区格式）
    expect(screen.getAllByText(/kirito/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/kirito@example\.com/).length).toBeGreaterThan(0);
    expect(screen.getAllByText("2026-12-18 09:15:00").length).toBeGreaterThanOrEqual(1);
    // refs 徽标
    expect(screen.getByText("main")).toBeInTheDocument();
    // 父提交链接 → /commit/<parent>
    const parentLink = screen.getByTestId("parent-link-0");
    expect(parentLink).toHaveAttribute("href", `/commit/${H.c3}`);
    // 浏览该提交文件树的入口 → /tree/<hash>
    expect(screen.getByTestId("browse-tree-link")).toHaveAttribute("href", `/tree/${H.c4}`);
    // 面包屑返回提交图（顶栏导航也有一个「提交图」链接，取面包屑里那个）
    const crumbNav = screen.getByRole("navigation", { name: "面包屑" });
    expect(within(crumbNav).getByRole("link", { name: "提交图" })).toHaveAttribute("href", "/");
  });

  it("默认选中第一个文件并自动请求 diff；文件行显示状态徽标与 +/- 行数", async () => {
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/${H.c4}`]: { body: makeCommitDetail() },
      [diffUrl(H.c4, "README.md")]: { body: makeModifiedDiff() },
      [diffUrl(H.c4, "docs/internals.md")]: { body: makeDiff() },
    });

    renderApp(`/commit/${H.c4}`);

    // 文件列表
    const readme = await screen.findByTestId("file-row-README.md");
    const internals = screen.getByTestId("file-row-docs/internals.md");
    // Rows render before the effect that selects the first file has committed;
    // on slower CI runners wait for that state instead of asserting immediately.
    await waitFor(() => expect(readme).toHaveAttribute("aria-pressed", "true"));
    expect(internals).toHaveAttribute("aria-pressed", "false");
    expect(readme).toHaveTextContent("修改");
    expect(readme).toHaveTextContent("+3");
    expect(readme).toHaveTextContent("−1");
    expect(internals).toHaveTextContent("新增");
    expect(internals).toHaveTextContent("+24");

    // 自动加载第一个文件（README.md）的 diff
    await waitFor(() => expect(mock.urls()).toContain(diffUrl(H.c4, "README.md")));
    const diff = await screen.findByTestId("diff-view");
    expect(diff).toHaveTextContent("README.md");
    await waitFor(() => expect(diff).toHaveTextContent("new line"));
    // unified diff 行分类
    expect(within(diff).getAllByText("new line").length).toBe(1);
    expect(diff.querySelectorAll('[data-kind="add"]').length).toBe(2);
    expect(diff.querySelectorAll('[data-kind="del"]').length).toBe(1);
    expect(diff.querySelectorAll('[data-kind="context"]').length).toBe(2);
    // hunk 头
    expect(diff).toHaveTextContent("@ @".replace(" ", ""));
    expect(diff.textContent).toContain("-1,4 +1,5 # mygit");
  });

  it("点击第二个文件：选中高亮切换、请求对应 diff、显示新增行", async () => {
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/${H.c4}`]: { body: makeCommitDetail() },
      [diffUrl(H.c4, "README.md")]: { body: makeModifiedDiff() },
      [diffUrl(H.c4, "docs/internals.md")]: { body: makeDiff() },
    });
    const user = userEvent.setup();
    renderApp(`/commit/${H.c4}`);

    const internals = await screen.findByTestId("file-row-docs/internals.md");
    await user.click(internals);

    await waitFor(() => expect(mock.urls()).toContain(diffUrl(H.c4, "docs/internals.md")));
    expect(internals).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByTestId("file-row-README.md")).toHaveAttribute("aria-pressed", "false");

    await waitFor(() => {
      const diff = screen.getByTestId("diff-view");
      expect(diff).toHaveTextContent("# Git 内部原理");
      expect(diff.querySelectorAll('[data-kind="add"]').length).toBe(3);
    });
  });

  it("binary 文件：显示「二进制文件」提示，不渲染 patch 行", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/${H.c6}`]: { body: makeMixedCommitDetail() },
      [diffUrl(H.c6, "assets/logo.png")]: {
        body: {
          rev: H.c6,
          path: "assets/logo.png",
          old_path: null,
          status: "added",
          binary: true,
          truncated: false,
          additions: 0,
          deletions: 0,
          patch: "",
        },
      },
      [diffUrl(H.c6, "docs/internals.md")]: { body: makeDiff() },
    });

    renderApp(`/commit/${H.c6}`);

    // 第一个文件是 binary → 自动选中并请求 diff
    await waitFor(() => expect(screen.getByTestId("file-row-assets/logo.png")).toHaveAttribute("aria-pressed", "true"));
    expect(await screen.findByTestId("diff-binary")).toHaveTextContent("二进制文件");
    expect(screen.queryByTestId("diff-empty")).not.toBeInTheDocument();
    // 文件行显示 bin 徽标而不是 +/- 行数
    expect(screen.getByTestId("file-row-assets/logo.png")).toHaveTextContent("bin");
  });

  it("空 patch：显示「没有文本差异」提示（不当作 binary）", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/${H.c6}`]: { body: makeMixedCommitDetail() },
      [diffUrl(H.c6, "assets/logo.png")]: {
        body: {
          rev: H.c6,
          path: "assets/logo.png",
          old_path: null,
          status: "added",
          binary: true,
          truncated: false,
          additions: 0,
          deletions: 0,
          patch: "",
        },
      },
      [diffUrl(H.c6, "empty.txt")]: {
        body: {
          rev: H.c6,
          path: "empty.txt",
          old_path: null,
          status: "added",
          binary: false,
          truncated: false,
          additions: 0,
          deletions: 0,
          patch: "",
        },
      },
      [diffUrl(H.c6, "docs/internals.md")]: { body: makeDiff() },
    });
    const user = userEvent.setup();
    renderApp(`/commit/${H.c6}`);

    await screen.findByTestId("diff-binary");
    await user.click(screen.getByTestId("file-row-empty.txt"));
    expect(await screen.findByTestId("diff-empty")).toHaveTextContent("没有文本差异");
  });

  it("truncated patch：显示截断提示，同时保留已返回的 patch 行", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/${H.c6}`]: { body: makeMixedCommitDetail() },
      [diffUrl(H.c6, "assets/logo.png")]: {
        body: {
          rev: H.c6,
          path: "assets/logo.png",
          old_path: null,
          status: "added",
          binary: true,
          truncated: false,
          additions: 0,
          deletions: 0,
          patch: "",
        },
      },
      [diffUrl(H.c6, "docs/new-name.md")]: {
        body: {
          rev: H.c6,
          path: "docs/new-name.md",
          old_path: "docs/old-name.md",
          status: "renamed",
          binary: false,
          truncated: true,
          additions: 1,
          deletions: 1,
          patch: [
            "diff --git a/docs/old-name.md b/docs/new-name.md",
            "similarity index 90%",
            "rename from docs/old-name.md",
            "rename to docs/new-name.md",
            "--- a/docs/old-name.md",
            "+++ b/docs/new-name.md",
            "@@ -1,1 +1,1 @@",
            "-old",
            "+new",
          ].join("\n"),
        },
      },
      [diffUrl(H.c6, "docs/internals.md")]: { body: makeDiff() },
    });
    const user = userEvent.setup();
    renderApp(`/commit/${H.c6}`);

    await screen.findByTestId("diff-binary");
    const renamedRow = screen.getByTestId("file-row-docs/new-name.md");
    // renamed 同时展示旧路径与状态徽标
    expect(renamedRow).toHaveTextContent("重命名");
    expect(renamedRow).toHaveTextContent("docs/old-name.md");
    await user.click(renamedRow);

    expect(await screen.findByTestId("diff-truncated")).toHaveTextContent("200,000");
    const diff = screen.getByTestId("diff-view");
    expect(diff).toHaveTextContent("rename from docs/old-name.md");
    expect(diff).toHaveTextContent("new");
    expect(diff.querySelectorAll('[data-kind="del"]').length).toBe(1);
  });

  it("diff 请求返回 500：显示错误 message，并可通过重试恢复", async () => {
    let calls = 0;
    routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/${H.c4}`]: { body: makeCommitDetail() },
      [diffUrl(H.c4, "README.md")]: () => {
        calls += 1;
        return calls === 1
          ? { status: 500, body: { error: { code: "internal_error", message: "Diff engine exploded" } } }
          : { body: makeModifiedDiff() };
      },
      [diffUrl(H.c4, "docs/internals.md")]: { body: makeDiff() },
    });
    const user = userEvent.setup();
    renderApp(`/commit/${H.c4}`);

    expect(await screen.findByText("加载 diff 失败")).toBeInTheDocument();
    expect(screen.getByText("Diff engine exploded")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "重试" }));
    await waitFor(() => expect(screen.getByTestId("diff-view")).toHaveTextContent("new line"));
    expect(calls).toBe(2);
  });

  it("404 未知提交：显示「未找到提交」并可返回提交图", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/deadbeef`]: {
        status: 404,
        body: { error: { code: "not_found", message: "Commit 'deadbeef' not found" } },
      },
    });

    renderApp("/commit/deadbeef");

    expect(await screen.findByText("未找到提交")).toBeInTheDocument();
    // 后端 error.message 展示在页面上（与「后端返回：」前缀在同一段落内）
    expect(screen.getByText(/Commit 'deadbeef' not found/)).toBeInTheDocument();
    // 返回提交图链接
    const back = screen.getByRole("link", { name: "返回提交图" });
    expect(back).toHaveAttribute("href", "/");
  });

  it("无效 rev（400 invalid_request）：显示无效引用提示与重试", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/zz`]: {
        status: 400,
        body: { error: { code: "invalid_request", message: "Invalid revision 'zz'" } },
      },
    });
    renderApp("/commit/zz");

    expect(await screen.findByText("无效的提交引用")).toBeInTheDocument();
    expect(screen.getByText("Invalid revision 'zz'")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "重试" })).toBeInTheDocument();
  });

  it("merge 提交：展示两个父提交链接与「第一父」标注，diff 基准提示", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/${H.c6}`]: { body: makeMixedCommitDetail() },
      [diffUrl(H.c6, "assets/logo.png")]: {
        body: {
          rev: H.c6,
          path: "assets/logo.png",
          old_path: null,
          status: "added",
          binary: true,
          truncated: false,
          additions: 0,
          deletions: 0,
          patch: "",
        },
      },
      [diffUrl(H.c6, "docs/internals.md")]: { body: makeDiff() },
    });
    renderApp(`/commit/${H.c6}`);

    expect(await screen.findByTestId("parent-link-0")).toHaveAttribute("href", `/commit/${H.c4}`);
    expect(screen.getByTestId("parent-link-1")).toHaveAttribute("href", `/commit/${H.c5}`);
    expect(screen.getByTestId("parent-link-0")).toHaveTextContent("第一父");
    expect(screen.getByTestId("parent-link-1")).toHaveTextContent("第 2 父");
    expect(screen.getByText(/合并提交的 diff 以第一父提交为基准/)).toBeInTheDocument();
    expect(screen.getByTestId("commit-stats")).toHaveTextContent("4 个文件");
    // merge 徽标、HEAD
    expect(screen.getAllByText("HEAD").length).toBeGreaterThan(0);
  });

  it("根提交（无父）：显示「无（根提交）」与空树基准提示", async () => {
    const root = makeCommitDetail({
      hash: H.c0,
      short: H.c0.slice(0, 7),
      parents: [],
      subject: "chore: 初始化仓库结构",
      message: "chore: 初始化仓库结构",
      is_head: false,
    });
    routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/${H.c0}`]: { body: root },
      [diffUrl(H.c0, "README.md")]: { body: makeModifiedDiff() },
    });
    renderApp(`/commit/${H.c0}`);

    expect(await screen.findByText("无（根提交）")).toBeInTheDocument();
    expect(screen.getByText(/diff 基准为空树/)).toBeInTheDocument();
  });

  it("加载期间显示加载态（不白屏）", async () => {
    const route = routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/${H.c4}`]: { body: makeCommitDetail() },
    });
    // 手动延迟 commit 响应，验证加载态
    const original = globalThis.fetch;
    const slowFetch = (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.startsWith(`/api/commits/${H.c4}`) && !url.includes("/diff")) {
        return new Promise<Response>((resolve) => {
          setTimeout(() => resolve(original(input, init)), 80);
        });
      }
      return original(input, init);
    };
    route.restore();
    globalThis.fetch = slowFetch as unknown as typeof fetch;

    renderApp(`/commit/${H.c4}`);
    expect(await screen.findByText(/正在加载提交/)).toBeInTheDocument();
    expect(await screen.findByTestId("full-hash")).toHaveTextContent(H.c4);
  });

  it("URL 中的 rev 被解码并用于请求（编码后的 hash 也能正确请求）", async () => {
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/${H.c4}`]: { body: makeCommitDetail() },
      [diffUrl(H.c4, "README.md")]: { body: makeModifiedDiff() },
      [diffUrl(H.c4, "docs/internals.md")]: { body: makeDiff() },
    });
    renderApp(`/commit/${encodeURIComponent(H.c4)}`);
    await screen.findByTestId("full-hash");
    expect(mock.urls()).toContain(`/api/commits/${H.c4}`);
  });

  it("mode-only 变更：文件行与 diff 显示 0/0，单文件 diff 展示 old/new mode 且不当作空 patch", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/${H.c4}`]: { body: makeModeChangeCommitDetail() },
      [diffUrl(H.c4, "notes.txt")]: { body: makeNoeolDiff() },
      [diffUrl(H.c4, "scripts/run.sh")]: { body: makeModeOnlyDiff() },
    });
    const user = userEvent.setup();
    renderApp(`/commit/${H.c4}`);

    // 文件列表：mode-only 文件行显示「修改」与 +0 / −0。
    const modeRow = await screen.findByTestId("file-row-scripts/run.sh");
    expect(modeRow).toHaveTextContent("修改");
    expect(modeRow).toHaveTextContent("+0");
    expect(modeRow).toHaveTextContent("−0");
    await user.click(modeRow);

    await waitFor(() =>
      expect(screen.getByTestId("diff-view")).toHaveTextContent("old mode 100644"),
    );
    const diff = screen.getByTestId("diff-view");
    expect(diff).toHaveTextContent("scripts/run.sh");
    expect(diff).toHaveTextContent("new mode 100755");
    // 0/0 统计仍显示；不会被误判为「没有文本差异」或二进制。
    expect(diff).toHaveTextContent("+0");
    expect(diff).toHaveTextContent("−0");
    expect(screen.queryByTestId("diff-empty")).not.toBeInTheDocument();
    expect(screen.queryByTestId("diff-binary")).not.toBeInTheDocument();
    // 只有文件头 + 两行 mode 元信息，没有 hunk / +− 行。
    expect(diff.querySelector(".diff__fileheader")).toHaveTextContent(
      "diff --git a/scripts/run.sh b/scripts/run.sh",
    );
    expect(
      Array.from(diff.querySelectorAll(".diff__line--meta")).map(
        (line) => line.querySelector(".diff__content")?.textContent,
      ),
    ).toEqual(["old mode 100644", "new mode 100755"]);
    expect(diff.querySelector(".diff__hunkheader")).toBeNull();
    expect(
      diff.querySelectorAll('[data-kind="add"], [data-kind="del"], [data-kind="context"]'),
    ).toHaveLength(0);
    // 提交级统计仍是完整值（另一个文件的 1 插入 1 删除）。
    expect(screen.getByTestId("commit-stats")).toHaveTextContent("2 个文件");
    expect(screen.getByTestId("commit-stats")).toHaveTextContent("+1");
    expect(screen.getByTestId("commit-stats")).toHaveTextContent("−1");
  });

  it("末尾换行变化：单文件 diff 展示 noeol 提示且行号/统计正确", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/${H.c4}`]: { body: makeModeChangeCommitDetail() },
      [diffUrl(H.c4, "notes.txt")]: { body: makeNoeolDiff() },
      [diffUrl(H.c4, "scripts/run.sh")]: { body: makeModeOnlyDiff() },
    });
    renderApp(`/commit/${H.c4}`);

    // notes.txt 是文件列表第一项，自动选中并请求 diff。
    const diff = await screen.findByTestId("diff-view");
    await waitFor(() => expect(diff).toHaveTextContent("No newline at end of file"));
    expect(diff).toHaveTextContent("notes.txt");
    const noeol = diff.querySelector(".diff__line--noeol")!;
    // 整行恰好一个反斜杠（与 git 原文一致）；noeol 提示行不占行号。
    expect(noeol.textContent).toBe("\\ No newline at end of file");
    expect(noeol.textContent?.match(/\\/g)).toHaveLength(1);
    expect(noeol.querySelectorAll(".diff__lineno")).toHaveLength(0);
    // 统计与 +/− 行号保留。
    expect(diff).toHaveTextContent("+1");
    expect(diff).toHaveTextContent("−1");
    const del = diff.querySelector('[data-kind="del"]')!;
    const add = diff.querySelector('[data-kind="add"]')!;
    expect(del.querySelectorAll(".diff__lineno")[0]).toHaveTextContent("2");
    expect(add.querySelectorAll(".diff__lineno")[1]).toHaveTextContent("2");
    expect(add).toHaveTextContent("beta");
    expect(screen.queryByTestId("diff-empty")).not.toBeInTheDocument();
  });

  it("从详情页点击「浏览该提交文件树」进入 /tree/<hash>", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits/${H.c4}`]: { body: makeCommitDetail() },
      [diffUrl(H.c4, "README.md")]: { body: makeModifiedDiff() },
      [diffUrl(H.c4, "docs/internals.md")]: { body: makeDiff() },
    });
    const user = userEvent.setup();
    renderApp(`/commit/${H.c4}`);

    const link = await screen.findByTestId("browse-tree-link");
    await user.click(link);
    await waitFor(() => expect(window.location.pathname).toBe(`/tree/${H.c4}`));
  });
});
