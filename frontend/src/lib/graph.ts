/**
 * Commit-graph layout — pure functions, no React, no DOM, no network.
 *
 * Input: commits in the order defined by the API contract (topological: every
 * commit appears before all of its parents; ties broken by author date desc,
 * then hash desc). Output: lane assignment, row assignment and the edges to
 * draw between adjacent rows.
 *
 * Contract requirement: truncated responses may have `parents` pointing at
 * hashes that are NOT present in the list. Such edges are simply ignored —
 * nothing is drawn (`dangling: true`), nothing throws.
 *
 * Visual model: one row per commit. Each row `r` owns the band between row `r`
 * and row `r+1`. Every edge is a segment inside a band:
 *   - a vertical run in a lane (`fromLane === toLane`) for a first-parent
 *     continuation or a lane passing by, or
 *   - a diagonal from the node's lane into the target lane for a merge parent
 *     or for a lane being absorbed by the node (the commit already has one
 *     segment per lane, so a "collapse" is simply the straight segment of the
 *     lower lane; no extra segment is needed).
 */

export interface GraphCommitInput {
  hash: string;
  parents: readonly string[];
}

export interface GraphRow {
  hash: string;
  /** Zero-based row index (same as the index in the commits array). */
  row: number;
  /** Lane (column) assigned to this commit's node. */
  lane: number;
}

/**
 * A drawable segment of a lane between two adjacent rows.
 *
 * - `from` is the upper commit of the band; `to` is the parent hash the lane
 *   is heading to (a commit in the list, or an off-list parent when
 *   `dangling`).
 * - `fromLane` is the lane at the top of the segment (the upper node's lane
 *   for a diagonal), `toLane` the lane at the bottom.
 * - `dangling` marks a target that is not in the returned list (or is not
 *   below the upper row); callers must not draw those.
 */
export interface GraphEdge {
  /** Upper commit of the row boundary. */
  from: string;
  /** Parent hash the lane is heading to (present in the list or not). */
  to: string;
  /** Lane the segment starts from at the upper row. */
  fromLane: number;
  /** Lane the segment ends at on the lower row. */
  toLane: number;
  fromRow: number;
  toRow: number;
  /** 0 = first parent / lane continuation, 1+ = merge parent. */
  parentIndex: number;
  /** True when the target is not part of the returned commit list. */
  dangling: boolean;
}

export interface GraphLayout {
  /** Node per input commit, in input order. */
  rows: GraphRow[];
  /** hash → node info. */
  nodes: Record<string, GraphRow>;
  /** Edges between adjacent rows (dangling ones included, flagged). */
  edges: GraphEdge[];
  /** Number of lanes actually used (max lane index + 1; 0 for empty input). */
  lanes: number;
}

/**
 * Assigns lanes to commits (top-to-bottom) and derives the edges.
 *
 * State: `lanes[i]` = hash the lane `i` is waiting for, or `null` when free.
 *
 * For each commit (row r):
 *   1. Its lane is the first lane already waiting for it; else the first free
 *      lane; else a brand-new lane.
 *   2. Every other lane that was waiting for it is freed — the node "absorbs"
 *      it. That lane's segment in the band above (row r-1 → r) already ends at
 *      the node's lane, so nothing extra is emitted for the collapse.
 *   3. Parent lanes are assigned: the first parent stays in the node's lane;
 *      each extra parent (merge) reuses a lane already waiting for it, else
 *      takes the first free lane, else opens a new lane. A merge parent placed
 *      outside the node's lane gets a diagonal from the node's lane in this
 *      band. A root commit frees its lane.
 *   4. The band row → row+1 is emitted: one vertical segment in every lane that
 *      carries a pending parent (including a dangling one, still flagged for
 *      callers that refuse to draw it), plus one diagonal per merge parent that
 *      was placed outside the node's lane.
 *
 * A pending parent that never appears in the list (truncated response) keeps
 * owning its lane; its segment is still emitted and flagged `dangling`, so
 * callers can omit it without losing the vertical continuity above.
 */
export function layoutGraph(commits: readonly GraphCommitInput[]): GraphLayout {
  const lanes: Array<string | null> = [];
  const rows: GraphRow[] = [];
  const nodes: Record<string, GraphRow> = {};
  const edges: GraphEdge[] = [];
  const hashToRow = new Map<string, number>();
  commits.forEach((commit, index) => {
    if (!hashToRow.has(commit.hash)) hashToRow.set(commit.hash, index);
  });

  const firstFreeLane = (): number => {
    const free = lanes.indexOf(null);
    if (free !== -1) return free;
    lanes.push(null);
    return lanes.length - 1;
  };

  /** Whether `hash` has a node strictly below `row` in the returned list. */
  const isReachableBelow = (hash: string, row: number): boolean => {
    const targetRow = hashToRow.get(hash);
    return targetRow !== undefined && targetRow > row;
  };

  for (let row = 0; row < commits.length; row += 1) {
    const commit = commits[row];
    const parents = commit.parents ?? [];
    const nextRow = row + 1;
    const hasNextRow = nextRow < commits.length;

    // 1. Locate (or open) the commit's lane.
    let lane = lanes.indexOf(commit.hash);
    if (lane === -1) lane = firstFreeLane();

    // 2. Collapse all other lanes that were waiting for this commit.
    for (let i = 0; i < lanes.length; i += 1) {
      if (i !== lane && lanes[i] === commit.hash) lanes[i] = null;
    }

    // 3. Assign parent lanes. The first parent continues in the node's lane;
    //    each extra parent reuses an existing lane, else takes a free lane,
    //    else opens a new one. A parent assigned to a lane other than the
    //    node's produces a diagonal from the node's lane in this band.
    const merges: Array<{ parent: string; lane: number; parentIndex: number }> = [];
    if (parents.length > 0) {
      const firstParent = parents[0];
      if (firstParent !== commit.hash) {
        // Defensive: a self-parent cannot continue the lane.
        lanes[lane] = firstParent;
      } else {
        lanes[lane] = null;
      }
    } else {
      lanes[lane] = null; // root commit frees its lane
    }
    for (let p = 1; p < parents.length; p += 1) {
      const parentHash = parents[p];
      if (parentHash === commit.hash) continue; // defensive: self-parent
      let target = lanes.indexOf(parentHash);
      if (target === -1) target = firstFreeLane();
      lanes[target] = parentHash;
      if (target !== lane) merges.push({ parent: parentHash, lane: target, parentIndex: p });
    }

    // 4. Emit the band between row and row+1: one vertical segment per lane
    //    that carries something (a pending parent), plus one diagonal per
    //    merge parent placed outside the node's lane.
    if (hasNextRow) {
      for (let i = 0; i < lanes.length; i += 1) {
        const owner = lanes[i];
        if (owner === null) continue;
        edges.push({
          from: commit.hash,
          to: owner,
          fromLane: i,
          toLane: i,
          fromRow: row,
          toRow: nextRow,
          parentIndex: 0,
          dangling: !isReachableBelow(owner, row),
        });
      }
      for (const merge of merges) {
        edges.push({
          from: commit.hash,
          to: merge.parent,
          fromLane: lane,
          toLane: merge.lane,
          fromRow: row,
          toRow: nextRow,
          parentIndex: merge.parentIndex,
          dangling: !isReachableBelow(merge.parent, row),
        });
      }
    }

    // 5. Record the node.
    const node: GraphRow = { hash: commit.hash, row, lane };
    rows.push(node);
    nodes[commit.hash] = node;
  }

  let laneCount = 0;
  for (const node of rows) laneCount = Math.max(laneCount, node.lane + 1);
  for (const edge of edges) laneCount = Math.max(laneCount, edge.fromLane + 1, edge.toLane + 1);

  return { rows, nodes, edges, lanes: laneCount };
}

/** Maximum lane index used + 1 (0 for an empty list). */
export function laneCount(layout: GraphLayout): number {
  let max = -1;
  for (const row of layout.rows) {
    if (row.lane > max) max = row.lane;
  }
  return max + 1;
}

/** Edges that should be drawn (dangling ones excluded). */
export function drawableEdges(layout: GraphLayout): GraphEdge[] {
  return layout.edges.filter((edge) => !edge.dangling);
}

export interface EdgeSegment {
  /** Lane occupied at the top of the segment. */
  fromLane: number;
  /** Lane occupied at the bottom of the segment. */
  toLane: number;
  /** Row where the segment starts (upper end). */
  fromRow: number;
  /** Row where the segment ends (lower end). */
  toRow: number;
  edge: GraphEdge;
}

/**
 * Returns the drawable segments to render. Dangling edges are dropped so a
 * truncated response never draws a broken line.
 */
export function edgeSegments(layout: GraphLayout): EdgeSegment[] {
  return layout.edges
    .filter((edge) => !edge.dangling)
    .map((edge) => ({
      fromLane: edge.fromLane,
      toLane: edge.toLane,
      fromRow: edge.fromRow,
      toRow: edge.toRow,
      edge,
    }));
}

/**
 * Returns the commit hashes reachable from `start` by following parents that
 * are present in `commits` (direction "ancestors") or children (direction
 * "descendants"). Off-list parents are ignored.
 */
export function reachableHashes(
  commits: readonly GraphCommitInput[],
  start: string,
  direction: "ancestors" | "descendants" = "ancestors",
): Set<string> {
  const present = new Set(commits.map((c) => c.hash));
  const children = new Map<string, string[]>();
  if (direction === "descendants") {
    for (const c of commits) {
      for (const p of c.parents ?? []) {
        if (!present.has(p)) continue;
        const list = children.get(p) ?? [];
        list.push(c.hash);
        children.set(p, list);
      }
    }
  }
  const seen = new Set<string>();
  const stack = [start];
  while (stack.length > 0) {
    const hash = stack.pop()!;
    if (seen.has(hash)) continue;
    seen.add(hash);
    if (direction === "ancestors") {
      const commit = commits.find((c) => c.hash === hash);
      for (const p of commit?.parents ?? []) {
        if (present.has(p) && !seen.has(p)) stack.push(p);
      }
    } else {
      for (const child of children.get(hash) ?? []) {
        if (!seen.has(child)) stack.push(child);
      }
    }
  }
  return seen;
}
