import { describe, expect, it } from "vitest";
import { drawableEdges, edgeSegments, laneCount, layoutGraph, reachableHashes } from "./graph";

const a = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
const b = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
const c = "cccccccccccccccccccccccccccccccccccccccc";
const d = "dddddddddddddddddddddddddddddddddddddddd";
const e = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee";
const f = "ffffffffffffffffffffffffffffffffffffffff";
const g = "1111111111111111111111111111111111111111";
const unknown = "9999999999999999999999999999999999999999";

/** Compact view of an edge for readable assertions. */
const tuple = (edge: {
  from: string;
  to: string;
  fromLane: number;
  toLane: number;
  fromRow: number;
  toRow: number;
  parentIndex: number;
  dangling: boolean;
}) => [edge.from, edge.to, edge.fromLane, edge.toLane, edge.fromRow, edge.toRow];

describe("layoutGraph — 线性历史", () => {
  const commits = [
    { hash: a, parents: [b] },
    { hash: b, parents: [c] },
    { hash: c, parents: [] },
  ];

  it("所有提交落在同一泳道，行号与输入顺序一致", () => {
    const layout = layoutGraph(commits);
    expect(layout.rows.map((r) => r.row)).toEqual([0, 1, 2]);
    expect(layout.rows.map((r) => r.lane)).toEqual([0, 0, 0]);
    expect(laneCount(layout)).toBe(1);
    expect(layout.lanes).toBe(1);
    expect(layout.nodes[a].lane).toBe(0);
    expect(layout.nodes[c].row).toBe(2);
  });

  it("相邻行之间的边正确连接父子：竖直、同泳道、没有悬空边", () => {
    const layout = layoutGraph(commits);
    expect(drawableEdges(layout).map(tuple)).toEqual([
      [a, b, 0, 0, 0, 1],
      [b, c, 0, 0, 1, 2],
    ]);
    expect(layout.edges.every((edge) => edge.dangling === false)).toBe(true);
    expect(layout.edges.every((edge) => edge.parentIndex === 0)).toBe(true);
  });

  it("最后一行（根提交）之后不再有边，不产生悬空边", () => {
    const layout = layoutGraph(commits);
    expect(layout.edges.some((edge) => edge.from === c)).toBe(false);
    expect(layout.edges).toHaveLength(2);
  });

  it("空输入返回空布局，不抛异常", () => {
    const layout = layoutGraph([]);
    expect(layout.rows).toEqual([]);
    expect(layout.nodes).toEqual({});
    expect(layout.edges).toEqual([]);
    expect(layout.lanes).toBe(0);
    expect(laneCount(layout)).toBe(0);
    expect(edgeSegments(layout)).toEqual([]);
  });
});

describe("layoutGraph — 分叉（两条分支共享父提交）", () => {
  //   a (feature)  -> c
  //   b (main)     -> c
  //   c            -> d
  //   d            -> []
  const commits = [
    { hash: a, parents: [c] },
    { hash: b, parents: [c] },
    { hash: c, parents: [d] },
    { hash: d, parents: [] },
  ];

  it("两条分支占据不同泳道，汇聚后的提交回到最左泳道", () => {
    const layout = layoutGraph(commits);
    expect(layout.rows[0].lane).toBe(0); // a
    expect(layout.rows[1].lane).toBe(1); // b 不能复用被 a->c 占用的 0 号泳道
    expect(layout.rows[2].lane).toBe(0); // c 回到等待它的最左泳道 0
    expect(layout.rows[3].lane).toBe(0); // d 继续在 0 号泳道
    expect(laneCount(layout)).toBe(2);
    expect(layout.lanes).toBe(2);
  });

  it("每条边只跨相邻一行；每个携带父提交的泳道恰好一段；无悬空边", () => {
    const layout = layoutGraph(commits);
    expect(drawableEdges(layout).map(tuple)).toEqual([
      // row0→row1：泳道 0 等 c（a 的第一父）
      [a, c, 0, 0, 0, 1],
      // row1→row2：泳道 0 仍在等 c（a 的延续），泳道 1 等 c（b 的第一父）— 两段都汇入 c 的节点
      [b, c, 0, 0, 1, 2],
      [b, c, 1, 1, 1, 2],
      // row2→row3：c 的第一父 d，竖直
      [c, d, 0, 0, 2, 3],
    ]);
    for (const edge of layout.edges) expect(edge.toRow - edge.fromRow).toBe(1);
    expect(layout.edges.every((edge) => edge.dangling === false)).toBe(true);
    expect(layout.edges.every((edge) => edge.parentIndex === 0)).toBe(true);
  });

  it("两条泳道的所有边都在已分配泳道范围内", () => {
    const layout = layoutGraph(commits);
    for (const edge of layout.edges) {
      expect(edge.fromLane).toBeGreaterThanOrEqual(0);
      expect(edge.toLane).toBeLessThan(layout.lanes);
    }
  });
});

describe("layoutGraph — merge（多父提交）", () => {
  //   e (merge) -> c (第一父), d (第二父)
  //   c         -> f
  //   d         -> f
  //   f         -> []
  const mergeGraph = [
    { hash: e, parents: [c, d] },
    { hash: c, parents: [f] },
    { hash: d, parents: [f] },
    { hash: f, parents: [] },
  ];

  it("merge 提交的两个父提交位于不同泳道，第二父占新泳道", () => {
    const layout = layoutGraph(mergeGraph);
    expect(layout.rows[0]).toMatchObject({ hash: e, lane: 0, row: 0 });
    expect(layout.rows[1]).toMatchObject({ hash: c, lane: 0, row: 1 });
    expect(layout.rows[2]).toMatchObject({ hash: d, lane: 1, row: 2 });
    expect(layout.rows[3]).toMatchObject({ hash: f, lane: 0, row: 3 });
    expect(laneCount(layout)).toBe(2);
    expect(layout.lanes).toBe(2);
  });

  it("merge 行带三条边：第一父竖直、第二父斜线（parentIndex=1）、第二父泳道的竖直段", () => {
    const layout = layoutGraph(mergeGraph);
    const fromMerge = layout.edges.filter((edge) => edge.from === e);
    expect(fromMerge.map(tuple)).toEqual([
      [e, c, 0, 0, 0, 1], // 第一父：留在节点泳道
      [e, d, 1, 1, 0, 1], // 第二父泳道的一段
      [e, d, 0, 1, 0, 1], // 第二父斜线：从节点泳道进入 1 号泳道
    ]);
    const firstParent = fromMerge.find((edge) => edge.to === c)!;
    const diagonal = fromMerge.find((edge) => edge.fromLane !== edge.toLane)!;
    expect(firstParent.parentIndex).toBe(0);
    expect(diagonal).toMatchObject({ fromLane: 0, toLane: 1, parentIndex: 1 });
    expect(fromMerge.every((edge) => edge.dangling === false)).toBe(true);
  });

  it("merge 之后的行：c 行带 0→0 与 1→1 两段，d 行带 0→0 与 1→1 两段（两分支各自向 f 收敛）", () => {
    const layout = layoutGraph(mergeGraph);
    expect(layout.edges.filter((edge) => edge.from === c).map(tuple)).toEqual([
      [c, f, 0, 0, 1, 2],
      [c, d, 1, 1, 1, 2],
    ]);
    expect(layout.edges.filter((edge) => edge.from === d).map(tuple)).toEqual([
      [d, f, 0, 0, 2, 3],
      [d, f, 1, 1, 2, 3],
    ]);
    expect(layout.edges.filter((edge) => edge.from === f)).toEqual([]);
  });

  it("所有边都跨 1 行，且无悬空边", () => {
    const layout = layoutGraph(mergeGraph);
    for (const edge of layout.edges) expect(edge.toRow - edge.fromRow).toBe(1);
    expect(layout.edges.every((edge) => edge.dangling === false)).toBe(true);
    expect(edgeSegments(layout)).toHaveLength(layout.edges.length);
  });

  it("第二父泳道被已有泳道复用时不会新开泳道，斜线从节点泳道连到复用泳道", () => {
    // g 的第一父 d 占 0 号泳道；e 在泳道 1（新开），第一父 c 占 1 号泳道，
    // 第二父 d 复用已经在等 d 的 0 号泳道。
    const graph = [
      { hash: g, parents: [d] }, // 泳道 0 等 d
      { hash: e, parents: [c, d] }, // 泳道 1：第一父 c → 1 号；第二父 d → 复用 0 号
      { hash: c, parents: [] },
      { hash: d, parents: [] },
    ];
    const layout = layoutGraph(graph);
    // g@0（0 号泳道等 d）；e 不能复用 0 号 → 新开 1 号；
    // e 的第一父 c → 1 号泳道；第二父 d 已由 0 号泳道等待 → 复用 0 号；
    // c 在 1 号泳道（0 号仍在等 d）；d 在 0 号泳道。
    expect(layout.rows.map((r) => r.lane)).toEqual([0, 1, 1, 0]);
    expect(layout.lanes).toBe(2);
    const fromE = layout.edges.filter((edge) => edge.from === e);
    // 第二父 d 的 0 号泳道竖直段；第一父 c 竖直在 1 号泳道；第二父 d 的斜线 1→0
    expect(fromE.map(tuple)).toEqual([
      [e, d, 0, 0, 1, 2],
      [e, c, 1, 1, 1, 2],
      [e, d, 1, 0, 1, 2],
    ]);
    expect(fromE.find((edge) => edge.fromLane !== edge.toLane)).toMatchObject({
      to: d,
      fromLane: 1,
      toLane: 0,
      parentIndex: 1,
    });
    for (const edge of layout.edges) expect(edge.toRow).toBeGreaterThan(edge.fromRow);
  });
});

describe("layoutGraph — 父提交不在列表（截断）", () => {
  const truncated = [
    { hash: a, parents: [b] },
    { hash: b, parents: [c] }, // c 不在列表
  ];

  it("悬空边被标记 dangling，且不会被 edgeSegments 输出（不画断边）", () => {
    const layout = layoutGraph(truncated);
    expect(layout.rows.map((row) => row.hash)).toEqual([a, b]);
    // 最后一行 b 的父提交 c 不在列表 → 有一条从 b 出发的悬空边（因没有下一行，按设计不发出）
    expect(layout.edges.map(tuple)).toEqual([[a, b, 0, 0, 0, 1]]);
    expect(layout.edges.every((edge) => edge.dangling === false)).toBe(true);
    expect(edgeSegments(layout).some((seg) => seg.edge.dangling)).toBe(false);
    expect(edgeSegments(layout).map((seg) => seg.edge.to)).toEqual([b]);
  });

  it("截断的 merge（第二父不在列表）：悬空竖直段与斜线都被标 dangling 并从可画段中剔除", () => {
    const layout = layoutGraph([
      { hash: e, parents: [c, unknown] },
      { hash: c, parents: [] },
    ]);
    const dangling = layout.edges.filter((edge) => edge.dangling);
    // 第二父 unknown 的泳道 1 竖直段 + 从节点泳道 0 到泳道 1 的斜线
    expect(dangling.map(tuple)).toEqual([
      [e, unknown, 1, 1, 0, 1],
      [e, unknown, 0, 1, 0, 1],
    ]);
    expect(dangling.map((edge) => edge.parentIndex).sort()).toEqual([0, 1]);
    expect(layout.edges.filter((edge) => !edge.dangling).map(tuple)).toEqual([[e, c, 0, 0, 0, 1]]);
    expect(edgeSegments(layout).every((seg) => seg.edge.to !== unknown)).toBe(true);
    expect(edgeSegments(layout)).toHaveLength(drawableEdges(layout).length);
    // 泳道计数仍包含悬空泳道
    expect(layout.lanes).toBe(2);
  });

  it("父提交是未知 hash、或指向更早的行时都不会崩溃", () => {
    const layout = layoutGraph([
      { hash: a, parents: [unknown] },
      { hash: b, parents: [a, unknown] },
    ]);
    expect(layout.rows).toHaveLength(2);
    expect(() => drawableEdges(layout)).not.toThrow();
    // row0：a 的泳道 0 等 unknown（悬空，因无下一行不发出；此处 b 在 row1 是 a 的...）
    // a 的父是 unknown；b 的父是 a（更早的行）→ 两行内无可画边，且不抛异常
    expect(layout.edges.every((edge) => edge.dangling || edge.toRow === edge.fromRow + 1)).toBe(true);
    expect(layout.nodes[a].row).toBe(0);
    expect(layout.nodes[b].row).toBe(1);
  });
});

describe("layoutGraph — 不变量", () => {
  it("对所有边：toRow === fromRow + 1；泳道索引不越界；from 一定是列表内提交", () => {
    const graph = [
      { hash: e, parents: [c, d] },
      { hash: c, parents: [f] },
      { hash: d, parents: [f] },
      { hash: f, parents: [] },
    ];
    const layout = layoutGraph(graph);
    const hashes = new Set(graph.map((commit) => commit.hash));
    for (const edge of layout.edges) {
      expect(edge.toRow).toBe(edge.fromRow + 1);
      expect(edge.fromLane).toBeGreaterThanOrEqual(0);
      expect(edge.toLane).toBeGreaterThanOrEqual(0);
      expect(edge.toLane).toBeLessThan(layout.lanes);
      expect(hashes.has(edge.from)).toBe(true);
    }
    for (const edge of drawableEdges(layout)) expect(hashes.has(edge.to)).toBe(true);
  });

  it("非 merge 提交每个泳道最多一段；merge 提交按父数多出斜线", () => {
    const graph = [
      { hash: e, parents: [c, d] },
      { hash: c, parents: [f] },
      { hash: d, parents: [f] },
      { hash: f, parents: [] },
    ];
    const layout = layoutGraph(graph);
    const from = (hash: string) => layout.edges.filter((edge) => edge.from === hash);
    // e：泳道 0（c）、泳道 1（d）、斜线 0→1（d）= 3 条
    expect(from(e)).toHaveLength(3);
    expect(from(e).filter((edge) => edge.fromLane !== edge.toLane)).toHaveLength(1);
    // c：泳道 0（f）、泳道 1（d）= 2 条，且没有斜线
    expect(from(c)).toHaveLength(2);
    expect(from(c).every((edge) => edge.fromLane === edge.toLane)).toBe(true);
    expect(from(f)).toHaveLength(0);
  });

  it("每条泳道在每一行带上最多出现一次（不会画出重叠的重复段）", () => {
    const graph = [
      { hash: e, parents: [c, d] },
      { hash: c, parents: [f] },
      { hash: d, parents: [f] },
      { hash: f, parents: [] },
    ];
    const layout = layoutGraph(graph);
    const seen = new Set<string>();
    for (const edge of layout.edges) {
      // 竖直段唯一；斜线允许与同一行带上的竖直段并存，但同一 (fromRow, fromLane, toLane) 不重复
      const key = `${edge.fromRow}:${edge.fromLane}:${edge.toLane}`;
      expect(seen.has(key)).toBe(false);
      seen.add(key);
    }
  });

  it("reachableHashes 只沿列表内父提交回溯/反向", () => {
    const graph = [
      { hash: a, parents: [b] },
      { hash: b, parents: [c] },
      { hash: c, parents: [] },
      { hash: d, parents: [a] },
    ];
    expect([...reachableHashes(graph, a)].sort()).toEqual([a, b, c].sort());
    expect([...reachableHashes(graph, d)].sort()).toEqual([a, b, c, d].sort());
    expect([...reachableHashes(graph, c, "descendants")].sort()).toEqual([a, b, c, d].sort());
  });
});
