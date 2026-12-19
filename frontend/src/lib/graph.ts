/**
 * Commit-graph layout — pure functions, no React, no DOM, no network.
 *
 * Input: commits in the order defined by the API contract (topological: every
 * commit appears before all of its parents; ties broken by author date desc,
 * then hash desc). Output: lane/row assignment for every node and the edges to
 * draw between parents and children.
 *
 * Contract requirement: truncated responses may have `parents` pointing at
 * hashes that are NOT present in the list. Such edges are simply ignored —
 * nothing is drawn (`dangling: true`), nothing throws.
 *
 * Visual model (direct parent-child edges):
 *
 *   - One row per commit, one node per commit at `(row, lane)`.
 *   - For every commit and every parent in `commit.parents` (index preserved as
 *     `parentIndex`) there is exactly ONE edge from the commit node to the
 *     parent node. Because the input is topological, a parent in the list sits
 *     on a lower row, so an edge may span several rows; it is vertical when the
 *     two nodes share a lane and a curve/diagonal otherwise.
 *   - There are no "pass-by" vertical segments. Every lane that was waiting for
 *     the same commit converges into that commit's node: the edge's `toLane` is
 *     always the parent node's lane and its `toRow` the parent node's row.
 *   - A parent that is not in the returned list (truncated response), or that
 *     is not below the commit (malformed input: parent above / self-parent), is
 *     emitted as `dangling: true`. Callers must not draw those edges; `toLane`
 *     still names a valid lane (the parent's node lane when present, otherwise
 *     the lane reserved for it while assigning lanes).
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
 * A direct parent-child edge: one per entry in a commit's `parents` array.
 *
 * - `from` is the child commit (always a node in `nodes`); `to` is the parent
 *   hash. For a drawable edge `to` is also a node in `nodes`.
 * - `fromLane`/`fromRow` are the child node's lane/row.
 * - For a drawable edge `toLane`/`toRow` are the parent node's lane/row, and
 *   `toRow > fromRow` always holds.
 * - `dangling` marks a parent that is missing from the returned list (or is not
 *   below the child). Callers must not draw those; `toLane` is still a valid
 *   lane in `[0, lanes)` and `toRow` is the parent's row when it exists in the
 *   list, otherwise `rows.length` (one past the last row).
 */
export interface GraphEdge {
  /** Child commit hash (always present in `nodes`). */
  from: string;
  /** Parent commit hash (present in the list or not). */
  to: string;
  /** Lane of the child node at the top of the edge. */
  fromLane: number;
  /** Lane of the parent node at the bottom of the edge (target lane). */
  toLane: number;
  /** Row of the child node (top of the edge). */
  fromRow: number;
  /** Row of the parent node (bottom of the edge), or `rows.length` if absent. */
  toRow: number;
  /** 0 = first parent, 1+ = merge parents. */
  parentIndex: number;
  /** True when the target is not part of the returned commit list (or not below). */
  dangling: boolean;
}

export interface GraphLayout {
  /** Node per input commit, in input order. */
  rows: GraphRow[];
  /** hash → node info. */
  nodes: Record<string, GraphRow>;
  /**
   * One edge per parent relation (dangling ones included, flagged), emitted in
   * commit order and then parent order.
   */
  edges: GraphEdge[];
  /**
   * Number of lanes actually used: max lane index over nodes and edges + 1
   * (0 for empty input). May include a lane reserved for a dangling parent.
   */
  lanes: number;
}

/**
 * Assigns lanes to commits (top-to-bottom) and derives the direct parent-child
 * edges. Two passes:
 *
 * Pass 1 — node lanes. State: `lanes[i]` = hash lane `i` is waiting for, or
 * `null` when free. For each commit (row r):
 *   1. Its lane is the leftmost lane already waiting for it; else the first
 *      free lane; else a brand-new lane.
 *   2. Every other lane that was waiting for it is freed — the node "absorbs"
 *      it. Since edges are derived from parent relations in pass 2, those lanes
 *      do not need an extra segment: every waiting child's edge will target the
 *      node's lane directly.
 *   3. Parent lanes: the first parent stays in the node's lane; each extra
 *      parent (merge) reuses a lane already waiting for it, else takes the
 *      first free lane, else opens a new lane. A root commit frees its lane.
 *      The lane chosen for each parent is remembered for dangling edges.
 *
 * Pass 2 — edges. For each commit (row r, lane l) and each parent (index p):
 *   - parent in the list and `row(parent) > r`:
 *       `{ from: commit.hash, to: parent, fromLane: l, toLane: lane(parent),
 *          fromRow: r, toRow: row(parent), parentIndex: p, dangling: false }`
 *   - otherwise (parent missing / parent above / self-parent): the same edge
 *     with `dangling: true` and a safe `toLane` (the parent node's lane when it
 *     exists, else the lane pass 1 reserved for it; `toRow` = parent row when
 *     present, else `rows.length`).
 *
 * A pending parent that never appears in the list (truncated response) keeps
 * owning its lane during pass 1, exactly as before; only its edge is flagged
 * `dangling`, so callers can omit it without losing the edges above it.
 */
export function layoutGraph(commits: readonly GraphCommitInput[]): GraphLayout {
  const pending: Array<string | null> = [];
  const rows: GraphRow[] = [];
  const nodes: Record<string, GraphRow> = {};

  const firstFreeLane = (): number => {
    const free = pending.indexOf(null);
    if (free !== -1) return free;
    pending.push(null);
    return pending.length - 1;
  };

  // `parentLanes[r][p]` = lane pass 1 reserved for commit r's p-th parent.
  // It is the fallback `toLane` for dangling edges whose parent is off-list.
  const parentLanes: number[][] = [];

  for (let row = 0; row < commits.length; row += 1) {
    const commit = commits[row];
    const parents = commit.parents ?? [];

    // 1. Locate (or open) the commit's lane: leftmost lane already waiting for
    //    this hash, else the first free lane, else a new lane.
    let lane = pending.indexOf(commit.hash);
    if (lane === -1) lane = firstFreeLane();

    // 2. Every other lane waiting for this commit is absorbed by its node.
    for (let i = 0; i < pending.length; i += 1) {
      if (i !== lane && pending[i] === commit.hash) pending[i] = null;
    }

    // 3. Assign parent lanes. The first parent stays in the node's lane; each
    //    extra parent reuses a waiting lane, else takes the first free lane,
    //    else opens a new one.
    const lanesForParents: number[] = [];
    if (parents.length > 0) {
      lanesForParents.push(lane);
      const firstParent = parents[0];
      if (firstParent !== commit.hash) {
        pending[lane] = firstParent;
      } else {
        // Defensive: a self-parent cannot continue the lane.
        pending[lane] = null;
      }
    } else {
      pending[lane] = null; // root commit frees its lane
    }
    for (let p = 1; p < parents.length; p += 1) {
      const parentHash = parents[p];
      if (parentHash === commit.hash) {
        // Defensive: a self-parent cannot continue a lane.
        lanesForParents.push(lane);
        continue;
      }
      let target = pending.indexOf(parentHash);
      if (target === -1) target = firstFreeLane();
      pending[target] = parentHash;
      lanesForParents.push(target);
    }
    parentLanes.push(lanesForParents);

    // 4. Record the node.
    const node: GraphRow = { hash: commit.hash, row, lane };
    rows.push(node);
    nodes[commit.hash] = node;
  }

  // Pass 2: one direct edge per parent relation, in commit order then parent
  // order. Endpoints are the actual node coordinates, so every edge converges
  // on its parent's node instead of floating in a side lane.
  const edges: GraphEdge[] = [];
  for (let row = 0; row < commits.length; row += 1) {
    const commit = commits[row];
    const parents = commit.parents ?? [];
    const from = rows[row];
    for (let p = 0; p < parents.length; p += 1) {
      const parentHash = parents[p];
      const parentNode = nodes[parentHash];
      const drawable = parentNode !== undefined && parentNode.row > from.row;
      if (drawable) {
        edges.push({
          from: commit.hash,
          to: parentHash,
          fromLane: from.lane,
          toLane: parentNode.lane,
          fromRow: from.row,
          toRow: parentNode.row,
          parentIndex: p,
          dangling: false,
        });
      } else {
        edges.push({
          from: commit.hash,
          to: parentHash,
          fromLane: from.lane,
          toLane:
            parentNode !== undefined ? parentNode.lane : parentLanes[row][p],
          fromRow: from.row,
          toRow: parentNode !== undefined ? parentNode.row : rows.length,
          parentIndex: p,
          dangling: true,
        });
      }
    }
  }

  let laneCount = 0;
  for (const node of rows) laneCount = Math.max(laneCount, node.lane + 1);
  for (const edge of edges) {
    laneCount = Math.max(laneCount, edge.fromLane + 1, edge.toLane + 1);
  }

  return { rows, nodes, edges, lanes: laneCount };
}

/** Maximum lane index used by nodes + 1 (0 for an empty list). */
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
  /** Lane of the child node at the top of the segment. */
  fromLane: number;
  /** Lane of the parent node at the bottom of the segment. */
  toLane: number;
  /** Row where the segment starts (upper end = child node). */
  fromRow: number;
  /** Row where the segment ends (lower end = parent node). */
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
