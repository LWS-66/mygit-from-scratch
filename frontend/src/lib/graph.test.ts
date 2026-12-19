import { describe, expect, it } from "vitest";
import {
  drawableEdges,
  edgeSegments,
  laneCount,
  layoutGraph,
  reachableHashes,
  type GraphCommitInput,
  type GraphEdge,
  type GraphLayout,
} from "./graph";

const a = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
const b = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
const c = "cccccccccccccccccccccccccccccccccccccccc";
const d = "dddddddddddddddddddddddddddddddddddddddd";
const e = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee";
const f = "ffffffffffffffffffffffffffffffffffffffff";
const g = "1111111111111111111111111111111111111111";
const unknown = "9999999999999999999999999999999999999999";

/** [from, to, fromLane, toLane, fromRow, toRow] — compact view of an edge. */
const tuple = (edge: GraphEdge) => [
  edge.from,
  edge.to,
  edge.fromLane,
  edge.toLane,
  edge.fromRow,
  edge.toRow,
];

/** [hash, row, lane] — compact view of a node. */
const rowTuple = (layout: GraphLayout) =>
  layout.rows.map((row) => [row.hash, row.row, row.lane]);

/** One key per parent relation in the input, with the parent index preserved. */
function parentRelations(commits: readonly GraphCommitInput[]): string[] {
  return commits.flatMap((commit) =>
    (commit.parents ?? []).map(
      (parent, parentIndex) => `${commit.hash}:${parent}:${parentIndex}`,
    ),
  );
}

/**
 * Structural invariants of the direct parent-child edge model. Every layout
 * produced from `commits` must satisfy all of them:
 *
 * - one node per commit, in input order, with valid lane/row coordinates;
 * - exactly one edge per parent relation (parentIndex preserved), no duplicates;
 * - every edge starts at its child node's coordinates;
 * - drawable edges end at the parent node's coordinates, below the child;
 * - dangling edges are exactly those whose parent is absent or not below;
 * - drawableEdges / edgeSegments expose only drawable edges;
 * - laneCount counts node lanes, layout.lanes covers nodes and all edges.
 */
function expectLayoutInvariants(
  commits: readonly GraphCommitInput[],
  layout: GraphLayout,
): void {
  // 1. One node per commit, in input order, at the commit's index.
  expect(layout.rows).toHaveLength(commits.length);
  commits.forEach((commit, index) => {
    const node = layout.nodes[commit.hash];
    expect(node).toBeDefined();
    expect(node.hash).toBe(commit.hash);
    expect(node.row).toBe(index);
    expect(Number.isInteger(node.lane)).toBe(true);
    expect(node.lane).toBeGreaterThanOrEqual(0);
    expect(layout.rows[index]).toEqual(node);
  });

  // 2. Every edge is one parent relation; parentIndex is preserved; none repeated.
  const relationKeys = parentRelations(commits);
  const edgeKeys = layout.edges.map(
    (edge) => `${edge.from}:${edge.to}:${edge.parentIndex}`,
  );
  expect(edgeKeys).toHaveLength(relationKeys.length);
  expect([...edgeKeys].sort()).toEqual([...relationKeys].sort());
  expect(new Set(edgeKeys).size).toBe(edgeKeys.length);

  // 3. Per-edge coordinate invariants.
  for (const edge of layout.edges) {
    const fromNode = layout.nodes[edge.from];
    expect(fromNode).toBeDefined();
    expect(edge.fromRow).toBe(fromNode.row);
    expect(edge.fromLane).toBe(fromNode.lane);
    expect(Number.isInteger(edge.toRow)).toBe(true);
    expect(Number.isInteger(edge.toLane)).toBe(true);
    expect(edge.toRow).toBeGreaterThanOrEqual(0);
    expect(edge.toLane).toBeGreaterThanOrEqual(0);
    expect(edge.toLane).toBeLessThan(layout.lanes);
    expect(edge.parentIndex).toBeGreaterThanOrEqual(0);

    const toNode = layout.nodes[edge.to];
    if (edge.dangling) {
      // Dangling: the parent is missing from the list or is not below the child.
      const parentIsBelow = toNode !== undefined && toNode.row > fromNode.row;
      expect(parentIsBelow).toBe(false);
      if (toNode !== undefined) {
        // A parent that exists above the child keeps its own coordinates.
        expect(edge.toRow).toBe(toNode.row);
        expect(edge.toLane).toBe(toNode.lane);
      } else {
        // An off-list parent is "below the list": toRow is one past the last row.
        expect(edge.toRow).toBe(layout.rows.length);
      }
    } else {
      // Drawable: both endpoints are nodes and the edge runs from child to parent.
      expect(toNode).toBeDefined();
      expect(edge.toLane).toBe(toNode.lane);
      expect(edge.toRow).toBe(toNode.row);
      expect(edge.toRow).toBeGreaterThan(edge.fromRow);
    }
  }

  // 4. drawableEdges / edgeSegments: dangling edges are never exposed as drawable.
  const drawable = layout.edges.filter((edge) => !edge.dangling);
  expect(drawableEdges(layout)).toEqual(drawable);
  const segments = edgeSegments(layout);
  expect(segments).toHaveLength(drawable.length);
  segments.forEach((segment, index) => {
    expect(segment.edge).toBe(drawable[index]);
    expect(segment.fromLane).toBe(drawable[index].fromLane);
    expect(segment.toLane).toBe(drawable[index].toLane);
    expect(segment.fromRow).toBe(drawable[index].fromRow);
    expect(segment.toRow).toBe(drawable[index].toRow);
    expect(segment.edge.dangling).toBe(false);
  });

  // 5. Lane accounting.
  const nodeLanes = layout.rows.map((row) => row.lane);
  expect(laneCount(layout)).toBe(
    nodeLanes.length === 0 ? 0 : Math.max(...nodeLanes) + 1,
  );
  const usedLanes = [
    ...nodeLanes,
    ...layout.edges.flatMap((edge) => [edge.fromLane, edge.toLane]),
  ];
  expect(layout.lanes).toBe(
    usedLanes.length === 0 ? 0 : Math.max(...usedLanes) + 1,
  );
}

/* -------------------------------------------------------------------------- */
/* Linear history                                                             */
/* -------------------------------------------------------------------------- */

describe("layoutGraph — 线性历史", () => {
  const commits = [
    { hash: a, parents: [b] },
    { hash: b, parents: [c] },
    { hash: c, parents: [] },
  ];

  it("所有提交落在同一泳道，行号与输入顺序一致", () => {
    const layout = layoutGraph(commits);
    expect(rowTuple(layout)).toEqual([
      [a, 0, 0],
      [b, 1, 0],
      [c, 2, 0],
    ]);
    expect(layout.nodes[a]).toEqual({ hash: a, row: 0, lane: 0 });
    expect(layout.nodes[c]).toEqual({ hash: c, row: 2, lane: 0 });
    expect(laneCount(layout)).toBe(1);
    expect(layout.lanes).toBe(1);
    expectLayoutInvariants(commits, layout);
  });

  it("边直接连接父子节点：竖直、同泳道、端点坐标与节点一致、无悬空边", () => {
    const layout = layoutGraph(commits);
    expect(drawableEdges(layout).map(tuple)).toEqual([
      [a, b, 0, 0, 0, 1],
      [b, c, 0, 0, 1, 2],
    ]);
    expect(layout.edges.every((edge) => edge.dangling === false)).toBe(true);
    expect(layout.edges.map((edge) => edge.parentIndex)).toEqual([0, 0]);
    // 每条边的起点/终点都精确等于 from/to 节点的 (row, lane)。
    for (const edge of drawableEdges(layout)) {
      expect(edge.fromLane).toBe(layout.nodes[edge.from].lane);
      expect(edge.toLane).toBe(layout.nodes[edge.to].lane);
      expect(edge.fromRow).toBe(layout.nodes[edge.from].row);
      expect(edge.toRow).toBe(layout.nodes[edge.to].row);
      expect(edge.toRow).toBeGreaterThan(edge.fromRow);
    }
    expectLayoutInvariants(commits, layout);
  });

  it("根提交（最后一行）没有父提交，不产生任何边", () => {
    const layout = layoutGraph(commits);
    expect(layout.edges.filter((edge) => edge.from === c)).toEqual([]);
    expect(layout.edges).toHaveLength(2);
  });
});

/* -------------------------------------------------------------------------- */
/* Empty input / single commit                                                */
/* -------------------------------------------------------------------------- */

describe("layoutGraph — 空输入与单提交", () => {
  it("空输入返回空布局，不抛异常", () => {
    const layout = layoutGraph([]);
    expect(layout.rows).toEqual([]);
    expect(layout.nodes).toEqual({});
    expect(layout.edges).toEqual([]);
    expect(layout.lanes).toBe(0);
    expect(laneCount(layout)).toBe(0);
    expect(drawableEdges(layout)).toEqual([]);
    expect(edgeSegments(layout)).toEqual([]);
    expectLayoutInvariants([], layout);
  });

  it("单个根提交只占 0 号泳道，不产生边", () => {
    const commits = [{ hash: a, parents: [] }];
    const layout = layoutGraph(commits);
    expect(rowTuple(layout)).toEqual([[a, 0, 0]]);
    expect(layout.nodes[a]).toEqual({ hash: a, row: 0, lane: 0 });
    expect(layout.edges).toEqual([]);
    expect(drawableEdges(layout)).toEqual([]);
    expect(laneCount(layout)).toBe(1);
    expect(layout.lanes).toBe(1);
    expectLayoutInvariants(commits, layout);
  });

  it("最后一行父提交不在列表时仍生成 dangling 边（不绘制、不崩溃）", () => {
    const commits = [{ hash: a, parents: [unknown] }];
    const layout = layoutGraph(commits);
    expect(rowTuple(layout)).toEqual([[a, 0, 0]]);
    expect(layout.edges).toHaveLength(1);
    expect(layout.edges[0]).toMatchObject({
      from: a,
      to: unknown,
      fromLane: 0,
      toLane: 0,
      fromRow: 0,
      toRow: 1,
      parentIndex: 0,
      dangling: true,
    });
    expect(drawableEdges(layout)).toEqual([]);
    expect(edgeSegments(layout)).toEqual([]);
    expect(layout.lanes).toBe(1);
    expect(laneCount(layout)).toBe(1);
    expectLayoutInvariants(commits, layout);
  });
});

/* -------------------------------------------------------------------------- */
/* Fork / join: a→c, b→c, c→d                                                 */
/* -------------------------------------------------------------------------- */

describe("layoutGraph — 分叉汇聚（a→c, b→c, c→d）", () => {
  // row0 a (lane0) ─┐
  // row1 b (lane1) ─┴→ row2 c (lane0) → row3 d (lane0)
  const commits = [
    { hash: a, parents: [c] },
    { hash: b, parents: [c] },
    { hash: c, parents: [d] },
    { hash: d, parents: [] },
  ];

  it("两条分支占据不同泳道，汇聚提交 c 回到等待它的最左泳道 0", () => {
    const layout = layoutGraph(commits);
    expect(rowTuple(layout)).toEqual([
      [a, 0, 0],
      [b, 1, 1],
      [c, 2, 0],
      [d, 3, 0],
    ]);
    expect(laneCount(layout)).toBe(2);
    expect(layout.lanes).toBe(2);
    expectLayoutInvariants(commits, layout);
  });

  it("b→c 从 lane1 斜入 lane0 的 c 节点，不存在 lane1 悬空竖线", () => {
    const layout = layoutGraph(commits);
    expect(drawableEdges(layout).map(tuple)).toEqual([
      [a, c, 0, 0, 0, 2], // 跨两行的竖直边，端点 = a、c 节点坐标
      [b, c, 1, 0, 1, 2], // 斜边：b 的 lane1 → c 的 lane0
      [c, d, 0, 0, 2, 3],
    ]);

    // b→c 的起点 = b 节点坐标，终点 = c 节点坐标。
    const fromB = drawableEdges(layout).find((edge) => edge.from === b)!;
    expect(fromB).toMatchObject({
      from: b,
      to: c,
      fromLane: 1,
      toLane: 0,
      fromRow: 1,
      toRow: 2,
      parentIndex: 0,
      dangling: false,
    });
    expect(fromB.fromLane).toBe(layout.nodes[b].lane);
    expect(fromB.toLane).toBe(layout.nodes[c].lane);
    expect(fromB.fromRow).toBe(layout.nodes[b].row);
    expect(fromB.toRow).toBe(layout.nodes[c].row);

    // 两条父边都汇入 c 的节点泳道（0）；旧语义里的 lane1→lane1 竖直段不复存在。
    const intoC = drawableEdges(layout).filter((edge) => edge.to === c);
    expect(intoC.map(tuple)).toEqual([
      [a, c, 0, 0, 0, 2],
      [b, c, 1, 0, 1, 2],
    ]);
    for (const edge of intoC) {
      expect(edge.toLane).toBe(layout.nodes[c].lane);
      expect(edge.toRow).toBe(layout.nodes[c].row);
    }
    expect(
      layout.edges.filter((edge) => edge.fromLane === 1 && edge.toLane === 1),
    ).toEqual([]);
    expect(layout.edges.filter((edge) => edge.toLane === 1)).toEqual([]);
    expect(layout.edges.every((edge) => edge.dangling === false)).toBe(true);
    expectLayoutInvariants(commits, layout);
  });

  it("每条边都跨行连接父子节点（没有过路/悬空段）", () => {
    const layout = layoutGraph(commits);
    for (const edge of layout.edges) {
      expect(edge.toRow).toBeGreaterThan(edge.fromRow);
      expect(edge.toRow).toBe(layout.nodes[edge.to].row);
      expect(edge.fromRow).toBe(layout.nodes[edge.from].row);
    }
    const segments = edgeSegments(layout);
    expect(segments).toHaveLength(3);
    expect(segments.every((segment) => !segment.edge.dangling)).toBe(true);
  });
});

/* -------------------------------------------------------------------------- */
/* Merge: e→c,d; c→f; d→f                                                     */
/* -------------------------------------------------------------------------- */

describe("layoutGraph — merge（e→c,d；c→f；d→f）", () => {
  // row0 e (lane0) ──→ c (lane0, row1) ──→ f (lane0, row3)
  //        └────────→ d (lane1, row2) ──→ f
  const mergeGraph = [
    { hash: e, parents: [c, d] },
    { hash: c, parents: [f] },
    { hash: d, parents: [f] },
    { hash: f, parents: [] },
  ];

  it("merge 的两个父提交位于不同泳道，第二父占新泳道", () => {
    const layout = layoutGraph(mergeGraph);
    expect(rowTuple(layout)).toEqual([
      [e, 0, 0],
      [c, 1, 0],
      [d, 2, 1],
      [f, 3, 0],
    ]);
    expect(laneCount(layout)).toBe(2);
    expect(layout.lanes).toBe(2);
    expectLayoutInvariants(mergeGraph, layout);
  });

  it("每个父关系只有一条边：e→c 竖直、e→d 斜线跨两行进入 d 节点", () => {
    const layout = layoutGraph(mergeGraph);
    const fromE = layout.edges.filter((edge) => edge.from === e);
    expect(fromE.map(tuple)).toEqual([
      [e, c, 0, 0, 0, 1], // 第一父：留在节点泳道
      [e, d, 0, 1, 0, 2], // 第二父：0→1 斜线，终点是 row2/lane1 的 d 节点
    ]);
    expect(fromE.map((edge) => edge.parentIndex)).toEqual([0, 1]);
    expect(fromE.every((edge) => edge.dangling === false)).toBe(true);

    const toD = fromE.find((edge) => edge.to === d)!;
    expect(toD).toMatchObject({
      fromLane: 0,
      toLane: 1,
      fromRow: 0,
      toRow: 2,
      parentIndex: 1,
    });
    expect(toD.fromLane).toBe(layout.nodes[e].lane);
    expect(toD.toLane).toBe(layout.nodes[d].lane);
    expect(toD.fromRow).toBe(layout.nodes[e].row);
    expect(toD.toRow).toBe(layout.nodes[d].row);
    expectLayoutInvariants(mergeGraph, layout);
  });

  it("d→f 从 lane1 斜入 f 的 lane0 节点；c→f 跨两行竖直；无重复/过路边", () => {
    const layout = layoutGraph(mergeGraph);
    const intoF = drawableEdges(layout).filter((edge) => edge.to === f);
    expect(intoF.map(tuple)).toEqual([
      [c, f, 0, 0, 1, 3], // 竖直跨两行
      [d, f, 1, 0, 2, 3], // 1→0 斜入 f 的节点
    ]);
    for (const edge of intoF) {
      expect(edge.toLane).toBe(layout.nodes[f].lane);
      expect(edge.toRow).toBe(layout.nodes[f].row);
      expect(edge.toRow).toBeGreaterThan(edge.fromRow);
    }

    const fromD = intoF.find((edge) => edge.from === d)!;
    expect(fromD).toMatchObject({
      from: d,
      to: f,
      fromLane: 1,
      toLane: 0,
      fromRow: 2,
      toRow: 3,
      parentIndex: 0,
      dangling: false,
    });
    expect(fromD.fromLane).toBe(layout.nodes[d].lane);
    expect(fromD.toLane).toBe(layout.nodes[f].lane);

    // 旧语义下 d 行会同时冒出 0→0 与 1→1 两段；新语义下 d 只有 d→f 一条，
    // c 只有 c→f 一条。
    expect(layout.edges.filter((edge) => edge.from === d)).toHaveLength(1);
    expect(layout.edges.filter((edge) => edge.from === c)).toHaveLength(1);
    expect(layout.edges).toHaveLength(4);
    expect(layout.edges.every((edge) => edge.dangling === false)).toBe(true);
    expectLayoutInvariants(mergeGraph, layout);
  });

  it("merge 之后 f 行不再发出边，所有边端点都等于节点坐标", () => {
    const layout = layoutGraph(mergeGraph);
    expect(layout.edges.filter((edge) => edge.from === f)).toEqual([]);
    for (const edge of drawableEdges(layout)) {
      expect(edge.fromLane).toBe(layout.nodes[edge.from].lane);
      expect(edge.toLane).toBe(layout.nodes[edge.to].lane);
      expect(edge.fromRow).toBe(layout.nodes[edge.from].row);
      expect(edge.toRow).toBe(layout.nodes[edge.to].row);
    }
    expectLayoutInvariants(mergeGraph, layout);
  });
});

/* -------------------------------------------------------------------------- */
/* Lane reuse                                                                 */
/* -------------------------------------------------------------------------- */

describe("layoutGraph — 泳道复用", () => {
  it("merge 的第二父复用已在等待它的泳道，不新开泳道；斜线汇入既有节点", () => {
    // g→d 占 0 号泳道；e 在 1 号泳道，第一父 c 留在 1 号，第二父 d 复用 0 号。
    const graph = [
      { hash: g, parents: [d] },
      { hash: e, parents: [c, d] },
      { hash: c, parents: [] },
      { hash: d, parents: [] },
    ];
    const layout = layoutGraph(graph);
    expect(rowTuple(layout)).toEqual([
      [g, 0, 0],
      [e, 1, 1],
      [c, 2, 1],
      [d, 3, 0],
    ]);
    expect(laneCount(layout)).toBe(2);
    expect(layout.lanes).toBe(2);
    expect(drawableEdges(layout).map(tuple)).toEqual([
      [g, d, 0, 0, 0, 3], // g→d：竖直跨三行，仍在 0 号泳道
      [e, c, 1, 1, 1, 2],
      [e, d, 1, 0, 1, 3], // e→d：复用已在等待 d 的 0 号泳道（斜线 1→0）
    ]);

    const reuse = layout.edges.find((edge) => edge.from === e && edge.to === d)!;
    expect(reuse).toMatchObject({
      fromLane: 1,
      toLane: 0,
      fromRow: 1,
      toRow: 3,
      parentIndex: 1,
      dangling: false,
    });
    expect(reuse.toLane).toBe(layout.nodes[d].lane);
    expect(reuse.toRow).toBe(layout.nodes[d].row);
    expect(layout.nodes[d].lane).toBe(0); // d 仍在既有泳道，没有新开泳道
    expect(layout.edges.every((edge) => !edge.dangling)).toBe(true);
    expectLayoutInvariants(graph, layout);
  });

  it("根提交释放的泳道会被后续 tip 复用，第二父仍可新开泳道", () => {
    const graph = [
      { hash: a, parents: [b] }, // row0：0 号泳道等 b
      { hash: b, parents: [] }, // row1：b 是根，释放 0 号泳道
      { hash: c, parents: [d, e] }, // row2：另一个 tip c 复用释放的 0 号泳道
      { hash: d, parents: [] },
      { hash: e, parents: [] },
    ];
    const layout = layoutGraph(graph);
    expect(rowTuple(layout)).toEqual([
      [a, 0, 0],
      [b, 1, 0],
      [c, 2, 0],
      [d, 3, 0],
      [e, 4, 1],
    ]);
    expect(drawableEdges(layout).map(tuple)).toEqual([
      [a, b, 0, 0, 0, 1],
      [c, d, 0, 0, 2, 3],
      [c, e, 0, 1, 2, 4], // 第二父 e 落在新开的 1 号泳道，斜线跨两行
    ]);
    expect(layout.nodes[c].lane).toBe(0);
    expect(layout.nodes[e].lane).toBe(1);
    expect(laneCount(layout)).toBe(2);
    expect(layout.lanes).toBe(2);
    expectLayoutInvariants(graph, layout);
  });
});

/* -------------------------------------------------------------------------- */
/* Multiple tips sharing a parent                                             */
/* -------------------------------------------------------------------------- */

describe("layoutGraph — 多分支 tip 共享父提交", () => {
  // 三个 tip a/b/c 都指向 d；d 在 row3 的最左等待泳道 0。
  const graph = [
    { hash: a, parents: [d] },
    { hash: b, parents: [d] },
    { hash: c, parents: [d] },
    { hash: d, parents: [] },
  ];

  it("三个 tip 各占一条泳道，三条父边全部汇入 d 的节点", () => {
    const layout = layoutGraph(graph);
    expect(rowTuple(layout)).toEqual([
      [a, 0, 0],
      [b, 1, 1],
      [c, 2, 2],
      [d, 3, 0],
    ]);
    expect(laneCount(layout)).toBe(3);
    expect(layout.lanes).toBe(3);
    expect(drawableEdges(layout).map(tuple)).toEqual([
      [a, d, 0, 0, 0, 3],
      [b, d, 1, 0, 1, 3],
      [c, d, 2, 0, 2, 3],
    ]);
    for (const edge of drawableEdges(layout)) {
      expect(edge.to).toBe(d);
      expect(edge.toLane).toBe(layout.nodes[d].lane);
      expect(edge.toRow).toBe(layout.nodes[d].row);
      expect(edge.fromLane).toBe(layout.nodes[edge.from].lane);
      expect(edge.fromRow).toBe(layout.nodes[edge.from].row);
    }
    // 没有悬空/过路边，也没有任何边停在 lane1 / lane2。
    expect(layout.edges.every((edge) => !edge.dangling)).toBe(true);
    expect(layout.edges.filter((edge) => edge.toLane !== 0)).toEqual([]);
    expectLayoutInvariants(graph, layout);
  });
});

/* -------------------------------------------------------------------------- */
/* Truncated parents                                                          */
/* -------------------------------------------------------------------------- */

describe("layoutGraph — 父提交不在列表（截断）", () => {
  it("最后一行父提交不在列表：仍生成 dangling 边但不绘制", () => {
    const truncated = [
      { hash: a, parents: [b] },
      { hash: b, parents: [c] }, // c 不在列表
    ];
    const layout = layoutGraph(truncated);
    expect(rowTuple(layout)).toEqual([
      [a, 0, 0],
      [b, 1, 0],
    ]);
    expect(layout.edges.map(tuple)).toEqual([
      [a, b, 0, 0, 0, 1],
      [b, c, 0, 0, 1, 2], // 最后一行也会生成 dangling 边；toRow = 列表末尾之后
    ]);
    expect(layout.edges.map((edge) => edge.dangling)).toEqual([false, true]);
    expect(drawableEdges(layout).map(tuple)).toEqual([[a, b, 0, 0, 0, 1]]);
    expect(edgeSegments(layout).map((segment) => segment.edge.to)).toEqual([b]);
    expect(edgeSegments(layout).some((segment) => segment.edge.dangling)).toBe(
      false,
    );
    expect(layout.lanes).toBe(1);
    expect(laneCount(layout)).toBe(1);
    expectLayoutInvariants(truncated, layout);
  });

  it("截断的 merge（第二父不在列表）：只生成一条 dangling 边，不画断线", () => {
    const truncated = [
      { hash: e, parents: [c, unknown] },
      { hash: c, parents: [] },
    ];
    const layout = layoutGraph(truncated);
    expect(rowTuple(layout)).toEqual([
      [e, 0, 0],
      [c, 1, 0],
    ]);
    expect(layout.edges.map(tuple)).toEqual([
      [e, c, 0, 0, 0, 1],
      [e, unknown, 0, 1, 0, 2], // 第二父预留 1 号泳道；toRow 指向列表之后
    ]);
    const dangling = layout.edges.filter((edge) => edge.dangling);
    expect(dangling).toHaveLength(1);
    expect(dangling[0]).toMatchObject({
      from: e,
      to: unknown,
      fromLane: 0,
      toLane: 1,
      fromRow: 0,
      toRow: 2,
      parentIndex: 1,
      dangling: true,
    });
    expect(dangling[0].toLane).toBeLessThan(layout.lanes);
    expect(drawableEdges(layout).map(tuple)).toEqual([[e, c, 0, 0, 0, 1]]);
    expect(
      edgeSegments(layout).every((segment) => segment.edge.to !== unknown),
    ).toBe(true);
    expect(edgeSegments(layout)).toHaveLength(drawableEdges(layout).length);
    // 泳道计数仍包含为悬空父提交预留的泳道；laneCount 只看节点。
    expect(layout.lanes).toBe(2);
    expect(laneCount(layout)).toBe(1);
    expectLayoutInvariants(truncated, layout);
  });

  it("父提交未知或不在下方（含自父提交）时只标 dangling，不崩溃", () => {
    const graph = [
      { hash: a, parents: [unknown] },
      { hash: b, parents: [a, unknown] }, // a 在 b 上方；unknown 不在列表
    ];
    const layout = layoutGraph(graph);
    expect(rowTuple(layout)).toEqual([
      [a, 0, 0],
      [b, 1, 1],
    ]);
    expect(drawableEdges(layout)).toEqual([]);
    expect(edgeSegments(layout)).toEqual([]);
    expect(layout.edges).toHaveLength(3);
    expect(layout.edges.every((edge) => edge.dangling)).toBe(true);
    expect(
      layout.edges.map(
        (edge) => `${edge.from}:${edge.to}:${edge.parentIndex}`,
      ),
    ).toEqual([`${a}:${unknown}:0`, `${b}:${a}:0`, `${b}:${unknown}:1`]);
    // 不在下方的父提交：toRow 指向父节点所在行（上方）。
    expect(layout.edges[1]).toMatchObject({
      from: b,
      to: a,
      fromRow: 1,
      toRow: 0,
      dangling: true,
    });
    // 未知父提交：toRow 指向列表之后。
    expect(layout.edges[0]).toMatchObject({
      from: a,
      to: unknown,
      fromRow: 0,
      toRow: 2,
      dangling: true,
    });
    expect(layout.edges[2]).toMatchObject({
      from: b,
      to: unknown,
      fromRow: 1,
      toRow: 2,
      dangling: true,
    });
    expect(() => drawableEdges(layout)).not.toThrow();
    expectLayoutInvariants(graph, layout);

    // 自父提交（畸形输入）：同样只标 dangling，不抛异常。
    const selfParent = [{ hash: a, parents: [a] }];
    const selfLayout = layoutGraph(selfParent);
    expect(selfLayout.edges).toHaveLength(1);
    expect(selfLayout.edges[0]).toMatchObject({
      from: a,
      to: a,
      fromLane: 0,
      toLane: 0,
      fromRow: 0,
      toRow: 0,
      parentIndex: 0,
      dangling: true,
    });
    expect(drawableEdges(selfLayout)).toEqual([]);
    expect(edgeSegments(selfLayout)).toEqual([]);
    expectLayoutInvariants(selfParent, selfLayout);
  });
});

/* -------------------------------------------------------------------------- */
/* Invariants on a mixed, non-trivial graph                                   */
/* -------------------------------------------------------------------------- */

describe("layoutGraph — 不变量（复杂混合图）", () => {
  it("多 tip + merge + 共享父 + 截断的混合图满足全部不变量", () => {
    // a→[c,d]; b→[d]; e→[c]; c→[f]; d→[f]; f→[unknown]
    const graph = [
      { hash: a, parents: [c, d] },
      { hash: b, parents: [d] },
      { hash: e, parents: [c] },
      { hash: c, parents: [f] },
      { hash: d, parents: [f] },
      { hash: f, parents: [unknown] },
    ];
    const layout = layoutGraph(graph);
    expectLayoutInvariants(graph, layout);
    expect(rowTuple(layout)).toEqual([
      [a, 0, 0],
      [b, 1, 2],
      [e, 2, 3],
      [c, 3, 0],
      [d, 4, 1],
      [f, 5, 0],
    ]);
    expect(laneCount(layout)).toBe(4);
    expect(layout.lanes).toBe(4);
    expect(drawableEdges(layout).map(tuple)).toEqual([
      [a, c, 0, 0, 0, 3],
      [a, d, 0, 1, 0, 4],
      [b, d, 2, 1, 1, 4],
      [e, c, 3, 0, 2, 3],
      [c, f, 0, 0, 3, 5],
      [d, f, 1, 0, 4, 5],
    ]);
    expect(
      layout.edges.filter((edge) => edge.dangling).map(tuple),
    ).toEqual([[f, unknown, 0, 0, 5, 6]]);
    // 每条可画边的端点都精确落在对应节点上。
    for (const edge of drawableEdges(layout)) {
      expect(edge.fromLane).toBe(layout.nodes[edge.from].lane);
      expect(edge.toLane).toBe(layout.nodes[edge.to].lane);
      expect(edge.fromRow).toBe(layout.nodes[edge.from].row);
      expect(edge.toRow).toBe(layout.nodes[edge.to].row);
      expect(edge.toRow).toBeGreaterThan(edge.fromRow);
    }
  });
});

/* -------------------------------------------------------------------------- */
/* reachableHashes (unchanged helper)                                         */
/* -------------------------------------------------------------------------- */

describe("reachableHashes", () => {
  const graph = [
    { hash: a, parents: [b, unknown] },
    { hash: b, parents: [c] },
    { hash: c, parents: [] },
    { hash: d, parents: [a] },
  ];

  it("只沿列表内父提交回溯/反向，忽略不在列表中的父提交", () => {
    expect([...reachableHashes(graph, a)].sort()).toEqual([a, b, c].sort());
    expect([...reachableHashes(graph, d)].sort()).toEqual(
      [a, b, c, d].sort(),
    );
    expect([...reachableHashes(graph, c, "descendants")].sort()).toEqual(
      [a, b, c, d].sort(),
    );
    // unknown 不在列表：祖先集合只包含起始节点本身。
    expect([...reachableHashes(graph, unknown)]).toEqual([unknown]);
  });
});
