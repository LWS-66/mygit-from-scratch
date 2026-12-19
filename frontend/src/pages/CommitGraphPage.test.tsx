import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import {
  emptyCommits,
  errorNotFound,
  featureCommits,
  forkJoinCommitsResponse,
  G,
  graphCommits,
  H,
  makeCommits,
  makeEmptyRepo,
  makeHashTargetCommits,
  makeRepo,
  makeTagTargetCommits,
  makeTruncatedCommits,
  mergeCommitsResponse,
} from "../test/fixtures";
import { routeFetch } from "../test/mockFetch";
import { renderApp } from "../test/render";

const repoRoute = () => ({ body: makeRepo() });

/* -------------------------------------------------------------------------- */
/* Graph geometry helpers                                                     */
/* -------------------------------------------------------------------------- */

interface NodePosition {
  x: number;
  y: number;
  lane: number;
}

/** All rendered graph nodes keyed by commit hash (centre + lane). */
function graphNodes(): Map<string, NodePosition> {
  const nodes = new Map<string, NodePosition>();
  for (const group of screen.getAllByTestId("graph-node")) {
    const hash = group.getAttribute("data-hash");
    const circle = group.querySelector("circle");
    if (!hash || !circle) throw new Error("graph node is missing data-hash or its circle");
    nodes.set(hash, {
      x: Number(circle.getAttribute("cx")),
      y: Number(circle.getAttribute("cy")),
      lane: Number(group.getAttribute("data-lane")),
    });
  }
  return nodes;
}

/** The rendered SVG node group for a commit hash. */
function nodeGroup(hash: string): Element {
  const group = screen
    .getAllByTestId("graph-node")
    .find((candidate) => candidate.getAttribute("data-hash") === hash);
  if (!group) throw new Error(`missing graph node for ${hash}`);
  return group;
}

/** The rendered SVG edge between two commit hashes. */
function edgeBetween(from: string, to: string): Element {
  const edge = screen
    .getAllByTestId("graph-edge")
    .find(
      (candidate) =>
        candidate.getAttribute("data-from") === from &&
        candidate.getAttribute("data-to") === to,
    );
  if (!edge) throw new Error(`missing graph edge ${from} → ${to}`);
  return edge;
}

/**
 * Extracts the start/end coordinates from a GraphCanvas path:
 * vertical edges are `M x1 y1 L x2 y2`, lane-changing edges are
 * `M x1 y1 C c1x c1y, c2x c2y, x2 y2`.
 */
function edgeEndpoints(edge: Element): {
  start: { x: number; y: number };
  end: { x: number; y: number };
} {
  const d = edge.getAttribute("d") ?? "";
  const numbers = (d.match(/-?\d+(?:\.\d+)?/g) ?? []).map(Number);
  expect(numbers.length).toBeGreaterThanOrEqual(4);
  return {
    start: { x: numbers[0], y: numbers[1] },
    end: { x: numbers[numbers.length - 2], y: numbers[numbers.length - 1] },
  };
}

/**
 * Asserts the direct parent-child geometry of every rendered edge:
 * - `from`/`to` are nodes in the SVG;
 * - lane/row attributes match the nodes' coordinates;
 * - the path starts and ends exactly at the child/parent node centres.
 */
function expectEdgesMeetNodes(): Element[] {
  const nodes = graphNodes();
  const edges = screen.getAllByTestId("graph-edge");
  expect(edges.length).toBeGreaterThan(0);
  for (const edge of edges) {
    const fromHash = edge.getAttribute("data-from")!;
    const toHash = edge.getAttribute("data-to")!;
    const from = nodes.get(fromHash);
    const to = nodes.get(toHash);
    expect(from).toBeDefined();
    expect(to).toBeDefined();
    expect(edge.getAttribute("data-dangling")).toBe("false");
    expect(Number(edge.getAttribute("data-from-lane"))).toBe(from!.lane);
    expect(Number(edge.getAttribute("data-to-lane"))).toBe(to!.lane);
    const { start, end } = edgeEndpoints(edge);
    expect(start).toEqual({ x: from!.x, y: from!.y });
    expect(end).toEqual({ x: to!.x, y: to!.y });
  }
  return edges;
}

/** Edge keys in render order, e.g. `"<from>→<to>"`. */
function edgeKeys(): string[] {
  return screen
    .getAllByTestId("graph-edge")
    .map((edge) => `${edge.getAttribute("data-from")}→${edge.getAttribute("data-to")}`);
}

/** Node lanes in render (row) order. */
function nodeLanes(): string[] {
  return screen.getAllByTestId("graph-node").map((node) => node.getAttribute("data-lane")!);
}

describe("提交图页面 /", () => {
  it("加载仓库与提交，渲染顶栏、概览、提交列表与直连父子边", async () => {
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      "/api/commits": { body: makeCommits() },
    });

    renderApp("/");

    // 顶栏：仓库名 + HEAD 状态（分支@短 hash）
    expect(await screen.findByTestId("repo-name")).toHaveTextContent("mygit-from-scratch");
    expect(await screen.findByTestId("head-status")).toHaveTextContent(`main@${H.c6.slice(0, 7)}`);

    // 提交列表：7 行，行序 = 拓扑序（c6, c4, c5, c3, c2, c1, c0）
    const rows = await screen.findAllByTestId("commit-row");
    expect(rows).toHaveLength(graphCommits.length);
    expect(rows.map((row) => row.getAttribute("data-hash"))).toEqual(
      graphCommits.map((commit) => commit.hash),
    );
    expect(rows[0]).toHaveTextContent("Merge branch 'feature/graph'");
    expect(rows[0]).toHaveTextContent(H.c6.slice(0, 7));
    expect(rows[0]).toHaveTextContent("kirito");
    expect(rows[0]).toHaveTextContent("2026-12-19 14:30");
    expect(rows[2]).toHaveTextContent("feat: 添加提交图布局算法");
    expect(rows[6]).toHaveTextContent("chore: 初始化仓库结构");

    // 每行只有一层 <li>（P2-9）：直接位于 <ol> 下，保留两个样式类与 data-hash。
    for (const row of rows) {
      expect(row.tagName).toBe("LI");
      expect(row.parentElement?.tagName).toBe("OL");
      expect(row.querySelector("li")).toBeNull();
      expect(row).toHaveClass("commit-list__item", "commit-row");
    }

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
    expect(within(rows[2]).getByText("feature/graph")).toBeInTheDocument();

    // 提交图 SVG：7 个节点、7 条父子边，无悬空边。
    expect(screen.getByTestId("graph-canvas")).toBeInTheDocument();
    expect(screen.getAllByTestId("graph-node")).toHaveLength(7);
    expect(nodeLanes()).toEqual(["0", "0", "1", "0", "0", "0", "0"]);
    expect(edgeKeys()).toEqual([
      `${H.c6}→${H.c4}`,
      `${H.c6}→${H.c5}`,
      `${H.c4}→${H.c3}`,
      `${H.c5}→${H.c3}`,
      `${H.c3}→${H.c2}`,
      `${H.c2}→${H.c1}`,
      `${H.c1}→${H.c0}`,
    ]);
    expect(
      screen
        .getAllByTestId("graph-edge")
        .every((edge) => edge.getAttribute("data-dangling") === "false"),
    ).toBe(true);
    // 每条边起终点 = 节点圆心；c5→c3 从 lane1 斜入 lane0 的 c3 节点。
    expectEdgesMeetNodes();
    const c5ToC3 = edgeBetween(H.c5, H.c3);
    expect(c5ToC3).toHaveAttribute("data-from-lane", "1");
    expect(c5ToC3).toHaveAttribute("data-to-lane", "0");
    expect(c5ToC3).toHaveAttribute("data-from-row", "2");
    expect(c5ToC3).toHaveAttribute("data-to-row", "3");

    // 默认查看 main：「浏览文件树」→ /tree/main。
    expect(screen.getByRole("link", { name: "浏览文件树" })).toHaveAttribute("href", "/tree/main");

    // 请求了 repo 与 commits（默认 limit 50 不带 branch 参数）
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

  it("父子边几何（a→c, b→c, c→d）：b→c 从 lane1 斜入 lane0 的 c 节点", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      "/api/commits": { body: forkJoinCommitsResponse },
    });
    renderApp("/");

    const rows = await screen.findAllByTestId("commit-row");
    expect(rows).toHaveLength(4);
    // a@lane0, b@lane1（0 号泳道已被 a→c 占用）, c@lane0（最左等待泳道）, d@lane0。
    expect(nodeLanes()).toEqual(["0", "1", "0", "0"]);
    expect(edgeKeys()).toEqual([
      `${G.a}→${G.c}`,
      `${G.b}→${G.c}`,
      `${G.c}→${G.d}`,
    ]);

    // b→c：lane1 → lane0，跨 row1 → row2；不是 lane1 的悬空竖线。
    const bToC = edgeBetween(G.b, G.c);
    expect(bToC).toHaveAttribute("data-from-lane", "1");
    expect(bToC).toHaveAttribute("data-to-lane", "0");
    expect(bToC).toHaveAttribute("data-from-row", "1");
    expect(bToC).toHaveAttribute("data-to-row", "2");
    // 起点 = b 节点 (lane1, row1) = (30, 66)；终点 = c 节点 (lane0, row2) = (14, 110)。
    expect(bToC.getAttribute("d")).toBe("M 30 66 C 30 88, 14 88, 14 110");
    // 没有任何边停在 lane1 的节点之外（无悬空/过路竖线）。
    expect(
      screen
        .getAllByTestId("graph-edge")
        .some((edge) => edge.getAttribute("data-to-lane") === "1"),
    ).toBe(false);

    // 所有边起终点 = 对应节点圆心；a→c（跨两行）与 c→d 为竖直边。
    expectEdgesMeetNodes();
    expect(edgeBetween(G.a, G.c).getAttribute("d")).toBe("M 14 22 L 14 110");
    expect(edgeBetween(G.c, G.d).getAttribute("d")).toBe("M 14 110 L 14 154");
  });

  it("merge 几何（e→c,d；c→f；d→f）：e→d 斜入 d，d→f 斜入 f 节点", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      "/api/commits": { body: mergeCommitsResponse },
    });
    renderApp("/");

    const rows = await screen.findAllByTestId("commit-row");
    expect(rows).toHaveLength(4);
    expect(nodeLanes()).toEqual(["0", "0", "1", "0"]);
    expect(edgeKeys()).toEqual([
      `${G.e}→${G.c}`,
      `${G.e}→${G.d}`,
      `${G.c}→${G.f}`,
      `${G.d}→${G.f}`,
    ]);

    // e→d：0→1，跨 row0 → row2（终点是 row2/lane1 的 d 节点）。
    const eToD = edgeBetween(G.e, G.d);
    expect(eToD).toHaveAttribute("data-from-lane", "0");
    expect(eToD).toHaveAttribute("data-to-lane", "1");
    expect(eToD).toHaveAttribute("data-from-row", "0");
    expect(eToD).toHaveAttribute("data-to-row", "2");
    expect(eToD.getAttribute("d")).toBe("M 14 22 C 14 66, 30 66, 30 110");

    // d→f：1→0，跨 row2 → row3（终点是 row3/lane0 的 f 节点）。
    const dToF = edgeBetween(G.d, G.f);
    expect(dToF).toHaveAttribute("data-from-lane", "1");
    expect(dToF).toHaveAttribute("data-to-lane", "0");
    expect(dToF).toHaveAttribute("data-from-row", "2");
    expect(dToF).toHaveAttribute("data-to-row", "3");
    expect(dToF.getAttribute("d")).toBe("M 30 110 C 30 132, 14 132, 14 154");

    // c→f 跨两行（row1 → row3）竖直。
    expect(edgeBetween(G.c, G.f).getAttribute("d")).toBe("M 14 66 L 14 154");
    // 旧语义下 d 行会多出 0→0 与 1→1 两段；新语义下 d 只有一条 d→f。
    expect(
      screen
        .getAllByTestId("graph-edge")
        .filter((edge) => edge.getAttribute("data-from") === G.d),
    ).toHaveLength(1);
    expectEdgesMeetNodes();
  });

  it("悬停提交行高亮对应图节点，移出列表后取消高亮", async () => {
    routeFetch({ "/api/repo": repoRoute(), "/api/commits": { body: makeCommits() } });
    const user = userEvent.setup();
    renderApp("/");

    const rows = await screen.findAllByTestId("commit-row");
    // c5（row2，非 HEAD）初始只有 1 个圆点；HEAD 节点 c6 默认 2 个。
    expect(nodeGroup(H.c5).querySelectorAll("circle")).toHaveLength(1);
    expect(nodeGroup(H.c6).querySelectorAll("circle")).toHaveLength(2);

    await user.hover(rows[2]);
    // 悬停高亮：c5 节点多出一个 r=9 的描边圆环；其它非 HEAD 节点不受影响。
    const rings = nodeGroup(H.c5).querySelectorAll("circle");
    expect(rings).toHaveLength(2);
    expect(rings[0]).toHaveAttribute("r", "9");
    expect(rings[0]).toHaveAttribute("fill", "none");
    expect(nodeGroup(H.c4).querySelectorAll("circle")).toHaveLength(1);

    // 指针移出列表（移到页面标题）→ ol 的 onMouseLeave 清除高亮。
    await user.hover(screen.getByRole("heading", { level: 1 }));
    expect(nodeGroup(H.c5).querySelectorAll("circle")).toHaveLength(1);
  });

  it("渲染提交图（含 merge 与悬停高亮）不产生任何 console.error / console.warn（无 validateDOMNesting）", async () => {
    routeFetch({ "/api/repo": repoRoute(), "/api/commits": { body: makeCommits() } });
    const errors: string[] = [];
    const warnings: string[] = [];
    const errorSpy = vi.spyOn(console, "error").mockImplementation((...args: unknown[]) => {
      errors.push(args.map((arg) => String(arg)).join(" "));
    });
    const warnSpy = vi.spyOn(console, "warn").mockImplementation((...args: unknown[]) => {
      warnings.push(args.map((arg) => String(arg)).join(" "));
    });
    const user = userEvent.setup();
    try {
      renderApp("/");
      const rows = await screen.findAllByTestId("commit-row");
      await screen.findByTestId("head-status");
      expect(rows).toHaveLength(7);
      expect(screen.getAllByTestId("graph-node")).toHaveLength(7);
      // 悬停也走一遍：onMouseEnter 挂在唯一一层 <li> 上，不应有嵌套告警。
      await user.hover(rows[2]);
      expect(errors.join("\n")).not.toContain("validateDOMNesting");
      expect(warnings.join("\n")).not.toContain("validateDOMNesting");
      // 整个渲染（含异步加载与悬停）没有任何 React 控制台警告。
      expect(errors).toEqual([]);
      expect(warnings).toEqual([]);
    } finally {
      errorSpy.mockRestore();
      warnSpy.mockRestore();
    }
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
    // 查看分支时「浏览文件树」仍指向该分支。
    expect(screen.getByRole("link", { name: "浏览文件树" })).toHaveAttribute(
      "href",
      "/tree/feature%2Fgraph",
    );
    // feature 分支图：c5→c3 竖直，c3→c2→c1；c1 的父 c0 不在列表 → 不画悬空边。
    expect(edgeKeys()).toEqual([
      `${H.c5}→${H.c3}`,
      `${H.c3}→${H.c2}`,
      `${H.c2}→${H.c1}`,
    ]);
    expectEdgesMeetNodes();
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

  it("?branch=<tag>：head 为 tag 目标提交，「浏览文件树」指向目标 hash 而非 /tree/main", async () => {
    // 仓库 HEAD 是 main@c6；tag v0.1.0 指向更早的 c4。
    const tagRepo = makeRepo({
      tags: [{ name: "v0.1.0", hash: H.c4, short: H.c4.slice(0, 7) }],
    });
    const mock = routeFetch({
      "/api/repo": { body: tagRepo },
      "/api/commits?branch=v0.1.0&limit=50": { body: makeTagTargetCommits() },
      "/api/commits": { body: makeCommits() },
    });
    renderApp("/?branch=v0.1.0");

    const rows = await screen.findAllByTestId("commit-row");
    expect(rows).toHaveLength(5);
    expect(mock.urls()).toContain("/api/commits?branch=v0.1.0&limit=50");
    // 响应：branch=null、head=c4；页面目标显示 tag 名，下拉保留该选项。
    expect(screen.getByTestId("graph-summary")).toHaveTextContent("v0.1.0");
    expect(screen.getByTestId("branch-select")).toHaveValue("v0.1.0");

    const treeLink = screen.getByRole("link", { name: "浏览文件树" });
    expect(treeLink).toHaveAttribute("href", `/tree/${H.c4}`);
    expect(treeLink.getAttribute("href")).not.toBe("/tree/main");
    expect(treeLink.getAttribute("href")).not.toContain(H.c6); // 不是仓库 HEAD
    expect(treeLink.getAttribute("href")).toMatch(/^\/tree\/[0-9a-f]{40}$/);
  });

  it("?branch=<commit hash>：head 为目标 commit，「浏览文件树」指向 /tree/<hash>", async () => {
    const mock = routeFetch({
      "/api/repo": repoRoute(),
      [`/api/commits?branch=${H.c3}&limit=50`]: { body: makeHashTargetCommits() },
      "/api/commits": { body: makeCommits() },
    });
    renderApp(`/?branch=${H.c3}`);

    const rows = await screen.findAllByTestId("commit-row");
    expect(rows).toHaveLength(4);
    expect(mock.urls()).toContain(`/api/commits?branch=${H.c3}&limit=50`);
    expect(screen.getByTestId("graph-summary")).toHaveTextContent(H.c3);

    const treeLink = screen.getByRole("link", { name: "浏览文件树" });
    expect(treeLink).toHaveAttribute("href", `/tree/${H.c3}`);
    expect(treeLink.getAttribute("href")).not.toBe("/tree/main");
    expect(treeLink.getAttribute("href")).not.toContain(H.c6); // 不是仓库 HEAD main@c6
    expect(treeLink.getAttribute("href")).toMatch(/^\/tree\/[0-9a-f]{40}$/);
  });

  it("父提交不在当前列表时（截断）不崩溃、不画悬空边", async () => {
    routeFetch({
      "/api/repo": repoRoute(),
      "/api/commits": { body: makeTruncatedCommits() },
    });
    renderApp("/?limit=50");

    const rows = await screen.findAllByTestId("commit-row");
    expect(rows).toHaveLength(5);
    // 只渲染可画边：最后一行 c2 的两个父提交（c1 / missingParent）都不在列表，
    // 只标 dangling、不画线；其余 5 条父子边仍完整渲染。
    expect(edgeKeys()).toEqual([
      `${H.c6}→${H.c4}`,
      `${H.c6}→${H.c5}`,
      `${H.c4}→${H.c3}`,
      `${H.c5}→${H.c3}`,
      `${H.c3}→${H.c2}`,
    ]);
    const edges = screen.getAllByTestId("graph-edge");
    expect(edges.some((edge) => edge.getAttribute("data-to") === H.missingParent)).toBe(false);
    expect(edges.some((edge) => edge.getAttribute("data-to") === H.c1)).toBe(false);
    expect(edges.every((edge) => edge.getAttribute("data-dangling") === "false")).toBe(true);
    expectEdgesMeetNodes();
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
