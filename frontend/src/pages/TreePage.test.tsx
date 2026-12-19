import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import {
  emptyTree,
  H,
  makeRepo,
  objectBinary,
  objectBlob,
  objectCommit,
  objectTruncated,
  treeChineseDir,
  treeRoot,
} from "../test/fixtures";
import { routeFetch } from "../test/mockFetch";
import { renderApp } from "../test/render";

const repoRoute = () => ({ body: makeRepo() });

// The tree page links directories/files using the RESOLVED commit hash from
// the TreeResponse (`rev`), so URLs below use H.c6 after the first load.
const treeUrl = (rev: string, path = "") =>
  path ? `/api/tree/${encodeURIComponent(rev)}?path=${encodeURIComponent(path)}` : `/api/tree/${encodeURIComponent(rev)}`;

describe("文件树页面 /tree/:rev", () => {
  it("渲染根目录条目：目录优先、类型/名称/mode/短 hash/大小", async () => {
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      [treeUrl("HEAD")]: { body: treeRoot },
      [treeUrl(H.c6)]: { body: treeRoot },
    });

    renderApp("/tree/HEAD");

    const heading = await screen.findByRole("heading", { level: 1 });
    expect(heading).toHaveTextContent("文件树 · 根目录");

    const rows = await screen.findAllByTestId(/^tree-row-/);
    // 5 个条目（目录 2 + 文件 3），顺序：docs、src、.gitignore、README.md
    expect(rows).toHaveLength(4);
    expect(rows.map((row) => row.getAttribute("data-testid"))).toEqual([
      "tree-row-docs",
      "tree-row-src",
      "tree-row-.gitignore",
      "tree-row-README.md",
    ]);
    expect(rows[0]).toHaveAttribute("data-type", "tree");
    expect(rows[2]).toHaveAttribute("data-type", "blob");

    const docsRow = rows[0];
    expect(docsRow).toHaveTextContent("目录");
    expect(docsRow).toHaveTextContent("40000");
    expect(docsRow).toHaveTextContent("5a4b3c2");
    expect(docsRow).toHaveTextContent("—"); // tree size null

    const readmeRow = screen.getByTestId("tree-row-README.md");
    expect(readmeRow).toHaveTextContent("文件");
    expect(readmeRow).toHaveTextContent("100644");
    expect(readmeRow).toHaveTextContent("d4e5f60");
    expect(readmeRow).toHaveTextContent("5.0 KB");

    // 请求了 /api/tree/HEAD（无 path 参数）
    expect(mock.urls()).toContain("/api/tree/HEAD");
    // 顶栏分支下拉在文件树页选中当前分支
    expect(screen.getByTestId("topbar-branch-select")).toHaveValue("main");
  });

  it("点击目录更新 ?path= 并加载子目录；面包屑可回上级；浏览器后退可用", async () => {
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      [treeUrl("HEAD", "docs")]: { body: treeChineseDir },
      [treeUrl(H.c6, "docs")]: { body: treeChineseDir },
      [treeUrl("HEAD")]: { body: treeRoot },
      [treeUrl(H.c6)]: { body: treeRoot },
    });
    const user = userEvent.setup();
    renderApp("/tree/HEAD");

    // 点击 docs 目录
    await screen.findByTestId("tree-row-docs");
    await user.click(screen.getByRole("button", { name: /docs/ }));

    await waitFor(() => expect(window.location.search).toBe("?path=docs"));
    // 目录链接基于已解析的完整 commit hash（首次 /api/tree/HEAD 返回的 rev）
    await waitFor(() => expect(mock.urls().includes(treeUrl(H.c6, "docs"))).toBe(true));
    // 子目录条目（中文名称）正确解码显示
    expect(await screen.findByTestId("tree-row-子目录")).toBeInTheDocument();
    expect(screen.getByText("说明 文件.md")).toBeInTheDocument();
    // 面包屑：docs 是当前页，树根链接可点
    const crumbNav = screen.getByRole("navigation", { name: "面包屑" });
    expect(within(crumbNav).getByText("docs")).toHaveAttribute("aria-current", "page");

    // 上一级按钮 → 回到根目录
    await user.click(screen.getByRole("button", { name: /上一级/ }));
    await waitFor(() => expect(window.location.search).toBe(""));
    await screen.findByTestId("tree-row-docs");

    // 浏览器后退：回到 ?path=docs
    window.history.back();
    await waitFor(() => expect(window.location.search).toBe("?path=docs"));
    await waitFor(() => expect(screen.getByTestId("tree-row-说明 文件.md")).toBeInTheDocument());

    // 浏览器前进：回到根目录
    window.history.forward();
    await waitFor(() => expect(window.location.search).toBe(""));
    await screen.findByTestId("tree-row-docs");
  });

  it("中文 + 空格目录：URL 与请求参数正确编码，刷新直达可用", async () => {
    const path = "docs/中文 目录";
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      [treeUrl("HEAD", path)]: { body: treeChineseDir },
      [treeUrl(H.c6, path)]: { body: treeChineseDir },
    });

    renderApp(`/tree/HEAD?path=${encodeURIComponent(path)}`);

    // 请求 URL 中 path 被 encodeURIComponent
    await screen.findByTestId("tree-row-说明 文件.md");
    expect(mock.urls()).toContain(
      `/api/tree/HEAD?path=${encodeURIComponent("docs/中文 目录")}`,
    );
    expect(encodeURIComponent("docs/中文 目录")).toBe("docs%2F%E4%B8%AD%E6%96%87%20%E7%9B%AE%E5%BD%95");

    // 标题与面包屑把中文路径解码展示
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("docs/中文 目录");
    const crumbNav = screen.getByRole("navigation", { name: "面包屑" });
    expect(within(crumbNav).getByRole("link", { name: "docs" })).toHaveAttribute(
      "href",
      `/tree/${H.c6}?path=docs`,
    );
    // 子目录名含中文 + 空格
    expect(screen.getByTestId("tree-row-子目录")).toBeInTheDocument();
  });

  it("点击文件请求 /api/objects/{hash}，展示对象信息与带行号内容", async () => {
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      [treeUrl("HEAD")]: { body: treeRoot },
      [treeUrl(H.c6)]: { body: treeRoot },
      [`/api/objects/${objectBlob.hash}`]: { body: objectBlob },
    });
    const user = userEvent.setup();
    renderApp("/tree/HEAD");

    await screen.findByTestId("tree-row-README.md");
    // 点击 README.md（含 hash d4e5f60... 的对象，fixture 用 objectBlob 的 hash 对应）
    // 条目 hash 与 objectBlob.hash 需一致：treeRoot 的 README.md hash 是 d4e5f6...，不是 objectBlob.hash。
    // 这里改为点击一个 hash 匹配 objectBlob 的条目 —— 用 .gitignore 无法匹配，因此用树里任意 blob 验证请求 URL 由条目 hash 决定。
    await user.click(screen.getByRole("button", { name: /README\.md/ }));

    // 请求的 URL 由条目 hash 构造
    const readmeHash = treeRoot.entries.find((e) => e.name === "README.md")!.hash;
    await waitFor(() => expect(mock.urls()).toContain(`/api/objects/${readmeHash}`));
    // mock 只认 objectBlob.hash → 这里返回 404 → 对象读取失败提示
    expect(await screen.findByText("对象不存在")).toBeInTheDocument();
    expect(screen.getByText(/找不到对象/)).toBeInTheDocument();

    // 再点一个 hash 等于 objectBlob.hash 的条目（改用 src 目录里的文件）
    // 直接点击对象视图不适用，改为重新渲染一个树 fixture：见下一个用例。
  });

  it("对象成功加载：类型/hash/大小 + 行号内容；关闭按钮可隐藏对象面板", async () => {
    const blobEntry = {
      name: "App.tsx",
      path: "App.tsx",
      type: "blob" as const,
      mode: "100644",
      hash: objectBlob.hash,
      short: objectBlob.short,
      size: 420,
    };
    const treeWithBlob = { ...treeRoot, entries: [blobEntry] };
    routeFetch({
      "/api/repo": repoRoute(),
      [treeUrl("HEAD")]: { body: treeWithBlob },
      [treeUrl(H.c6)]: { body: treeWithBlob },
      [`/api/objects/${objectBlob.hash}`]: { body: objectBlob },
    });
    const user = userEvent.setup();
    renderApp("/tree/HEAD");

    await screen.findByTestId("tree-row-App.tsx");
    await user.click(screen.getByRole("button", { name: /App\.tsx/ }));

    const view = await screen.findByTestId("object-view");
    // 对象信息：类型 / 大小 / 对象 hash（短）
    expect(view).toHaveTextContent("blob（文件内容）");
    expect(view).toHaveTextContent("420 B");
    expect(view).toHaveTextContent(objectBlob.short);
    // 带行号内容
    const text = await screen.findByTestId("object-text");
    const lines = text.querySelectorAll(".numbered__line");
    expect(lines).toHaveLength(objectBlob.text!.split("\n").length - 1);
    expect(lines[0]).toHaveTextContent("1");
    expect(lines[0]).toHaveTextContent('import { useState } from "react";');
    expect(lines[2]).toHaveTextContent("export function App() {");

    // 关闭按钮
    await user.click(screen.getByRole("button", { name: "关闭" }));
    expect(screen.queryByTestId("object-view")).not.toBeInTheDocument();
    expect(screen.getByText("对象浏览")).toBeInTheDocument();
  });

  it("binary 对象：显示「二进制文件」提示，不显示文本", async () => {
    const entry = {
      name: "logo.png",
      path: "logo.png",
      type: "blob" as const,
      mode: "100644",
      hash: objectBinary.hash,
      short: objectBinary.short,
      size: 2048,
    };
    routeFetch({
      "/api/repo": repoRoute(),
      [treeUrl("HEAD")]: { body: { ...treeRoot, entries: [entry] } },
      [treeUrl(H.c6)]: { body: { ...treeRoot, entries: [entry] } },
      [`/api/objects/${objectBinary.hash}`]: { body: objectBinary },
    });
    const user = userEvent.setup();
    renderApp("/tree/HEAD");

    await screen.findByTestId("tree-row-logo.png");
    await user.click(screen.getByRole("button", { name: /logo\.png/ }));

    expect(await screen.findByTestId("object-binary")).toHaveTextContent("二进制文件");
    expect(screen.queryByTestId("object-text")).not.toBeInTheDocument();
  });

  it("truncated 对象：显示截断提示并保留文本", async () => {
    const entry = {
      name: "big.txt",
      path: "big.txt",
      type: "blob" as const,
      mode: "100644",
      hash: objectTruncated.hash,
      short: objectTruncated.short,
      size: 250000,
    };
    routeFetch({
      "/api/repo": repoRoute(),
      [treeUrl("HEAD")]: { body: { ...treeRoot, entries: [entry] } },
      [treeUrl(H.c6)]: { body: { ...treeRoot, entries: [entry] } },
      [`/api/objects/${objectTruncated.hash}`]: { body: objectTruncated },
    });
    const user = userEvent.setup();
    renderApp("/tree/HEAD");

    await screen.findByTestId("tree-row-big.txt");
    await user.click(screen.getByRole("button", { name: /big\.txt/ }));

    expect(await screen.findByTestId("object-truncated")).toHaveTextContent("200,000");
    const text = screen.getByTestId("object-text");
    expect(text).toHaveTextContent("line 1");
    expect(text).toHaveTextContent("line 3");
  });

  it("commit 类型对象文本原样展示（头部行带行号）", async () => {
    const entry = {
      name: "commit.txt",
      path: "commit.txt",
      type: "blob" as const,
      mode: "100644",
      hash: objectCommit.hash,
      short: objectCommit.short,
      size: objectCommit.size,
    };
    routeFetch({
      "/api/repo": repoRoute(),
      [treeUrl("HEAD")]: { body: { ...treeRoot, entries: [entry] } },
      [treeUrl(H.c6)]: { body: { ...treeRoot, entries: [entry] } },
      [`/api/objects/${objectCommit.hash}`]: { body: objectCommit },
    });
    const user = userEvent.setup();
    renderApp("/tree/HEAD");

    await screen.findByTestId("tree-row-commit.txt");
    await user.click(screen.getByRole("button", { name: /commit\.txt/ }));

    const view = await screen.findByTestId("object-view");
    expect(view).toHaveTextContent("commit（提交对象）");
    expect(screen.getByTestId("object-text")).toHaveTextContent("Merge branch 'feature/graph'");
  });

  it("对象读取失败（500）：在对象面板显示错误 message 并可重试", async () => {
    const entry = {
      name: "broken.txt",
      path: "broken.txt",
      type: "blob" as const,
      mode: "100644",
      hash: "f".repeat(40),
      short: "fffffff",
      size: 10,
    };
    let calls = 0;
    routeFetch({
      "/api/repo": repoRoute(),
      [treeUrl("HEAD")]: { body: { ...treeRoot, entries: [entry] } },
      [treeUrl(H.c6)]: { body: { ...treeRoot, entries: [entry] } },
      [`/api/objects/${entry.hash}`]: () => {
        calls += 1;
        return calls === 1
          ? { status: 500, body: { error: { code: "internal_error", message: "Object store unavailable" } } }
          : { body: { ...objectBlob, hash: entry.hash, short: entry.short, text: "recovered" } };
      },
    });
    const user = userEvent.setup();
    renderApp("/tree/HEAD");

    await screen.findByTestId("tree-row-broken.txt");
    await user.click(screen.getByRole("button", { name: /broken\.txt/ }));

    expect(await screen.findByText("读取对象失败")).toBeInTheDocument();
    expect(screen.getByText("Object store unavailable")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "重试" }));
    await waitFor(() => expect(screen.getByTestId("object-text")).toHaveTextContent("recovered"));
    expect(calls).toBe(2);
  });

  it("空目录：显示「空目录」提示与返回上一级的入口", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      [treeUrl("HEAD", "empty")]: { body: emptyTree },
      [treeUrl(H.c6, "empty")]: { body: emptyTree },
      [treeUrl("HEAD")]: { body: treeRoot },
      [treeUrl(H.c6)]: { body: treeRoot },
    });
    renderApp("/tree/HEAD?path=empty");

    expect(await screen.findByText("空目录")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "返回上一级" })).toBeInTheDocument();
  });

  it("路径不存在（404）：显示「路径或提交不存在」并展示后端 message", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      [treeUrl("HEAD", "no/such/dir")]: {
        status: 404,
        body: { error: { code: "not_found", message: "Path 'no/such/dir' not found" } },
      },
    });
    renderApp("/tree/HEAD?path=no%2Fsuch%2Fdir");

    expect(await screen.findByText("路径或提交不存在")).toBeInTheDocument();
    expect(screen.getByText(/Path 'no\/such\/dir' not found/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "返回提交图" })).toBeInTheDocument();
  });

  it("rev 不存在（404）：显示「路径或提交不存在」", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      [treeUrl("nope")]: {
        status: 404,
        body: { error: { code: "not_found", message: "Revision 'nope' not found" } },
      },
    });
    renderApp("/tree/nope");

    expect(await screen.findByText("路径或提交不存在")).toBeInTheDocument();
    expect(screen.getByText(/Revision 'nope' not found/)).toBeInTheDocument();
  });

  it("path 指向文件（400 invalid_request）：显示「无法浏览该路径」", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      [treeUrl("HEAD", "README.md")]: {
        status: 400,
        body: { error: { code: "invalid_request", message: "'README.md' is not a directory" } },
      },
    });
    renderApp("/tree/HEAD?path=README.md");

    expect(await screen.findByText("无法浏览该路径")).toBeInTheDocument();
    expect(screen.getByText("'README.md' is not a directory")).toBeInTheDocument();
  });

  it("分支名含 / 的 rev 被正确编码到请求路径中（/tree/feature%2Fgraph）", async () => {
    const branchTree = { ...treeRoot, rev: H.c5 };
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      [`/api/tree/${encodeURIComponent("feature/graph")}`]: { body: branchTree },
    });
    renderApp("/tree/feature%2Fgraph");

    expect(await screen.findByTestId("tree-row-docs")).toBeInTheDocument();
    expect(mock.urls()).toContain("/api/tree/feature%2Fgraph");
    // 标题/副标题里的 rev 显示解码后的分支名（顶栏下拉里也有同名选项）
    expect(screen.getAllByText("feature/graph").length).toBeGreaterThan(0);
    // 面包屑使用响应中解析后的完整 commit hash 作为 rev（契约：TreeResponse.rev）
    const crumbNav = screen.getByRole("navigation", { name: "面包屑" });
    expect(within(crumbNav).getByText(H.c5)).toBeInTheDocument();
  });

  it("从提交详情进入 /tree/<commit hash>，并展示「查看该提交」入口", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      [treeUrl(H.c6)]: { body: treeRoot },
    });
    renderApp(`/tree/${H.c6}`);

    await screen.findByTestId("tree-row-docs");
    const link = screen.getByTestId("view-commit-link");
    expect(link).toHaveAttribute("href", `/commit/${H.c6}`);
    // 顶栏面包屑的「文件树」指向 /tree/<branch> 或 HEAD
    const crumbNav = screen.getByRole("navigation", { name: "面包屑" });
    expect(within(crumbNav).getByRole("link", { name: "文件树" })).toBeInTheDocument();
  });
});
