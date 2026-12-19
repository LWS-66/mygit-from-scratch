import { memo } from "react";
import { drawableEdges, type GraphLayout } from "../lib/graph";

export interface GraphCanvasProps {
  layout: GraphLayout;
  /** Row height in px; must match the CSS row height of the list. */
  rowHeight?: number;
  /** Horizontal distance between lane centres. */
  laneWidth?: number;
  /** Extra left padding before the first lane centre. */
  padX?: number;
  highlightHash?: string | null;
  headHash?: string | null;
}

const LANE_COLORS = [
  "#58a6ff",
  "#3fb950",
  "#d29922",
  "#bc8cff",
  "#ff7b72",
  "#39c5cf",
  "#f778ba",
  "#e3b341",
];

/** Colour for a lane, stable across renders so a branch keeps its colour. */
export function laneColor(lane: number): string {
  return LANE_COLORS[((lane % LANE_COLORS.length) + LANE_COLORS.length) % LANE_COLORS.length];
}

/**
 * SVG-only commit graph column. Rendered beside the commit list so the rows
 * (text) and the graph (SVG) always line up: row r is centred at
 * `rowHeight * r + rowHeight / 2`.
 *
 * Every edge in the layout is a segment between two adjacent rows: a vertical
 * run (`fromLane === toLane`) or a diagonal (merge / branch collapse).
 * Edges whose parent is missing from the list (dangling, truncated response)
 * are never drawn.
 */
export const GraphCanvas = memo(function GraphCanvas({
  layout,
  rowHeight = 44,
  laneWidth = 16,
  padX = 14,
  highlightHash = null,
  headHash = null,
}: GraphCanvasProps) {
  const laneCount = Math.max(1, layout.lanes);
  const width = Math.max(padX * 2 + laneCount * laneWidth, laneWidth + padX * 2);
  const height = Math.max(layout.rows.length * rowHeight, rowHeight);
  const edges = drawableEdges(layout);

  const x = (lane: number) => padX + lane * laneWidth;
  const y = (row: number) => row * rowHeight + rowHeight / 2;

  return (
    <svg
      className="graph-canvas"
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={`提交图：${layout.rows.length} 个提交，${laneCount} 条泳道`}
      data-testid="graph-canvas"
    >
      {edges.map((edge, index) => {
        const x1 = x(edge.fromLane);
        const y1 = y(edge.fromRow);
        const x2 = x(edge.toLane);
        const y2 = y(edge.toRow);
        // Colour follows the lower lane for verticals and the destination lane
        // for diagonals, so consecutive segments of one lane share a colour.
        const lowerLane = edge.toLane;
        const color = laneColor(lowerLane);
        const path =
          x1 === x2
            ? `M ${x1} ${y1} L ${x2} ${y2}`
            : `M ${x1} ${y1} C ${x1} ${(y1 + y2) / 2}, ${x2} ${(y1 + y2) / 2}, ${x2} ${y2}`;
        return (
          <path
            key={`${index}-${edge.fromRow}-${edge.fromLane}-${edge.toLane}-${edge.to}`}
            d={path}
            fill="none"
            stroke={color}
            strokeWidth={2}
            strokeLinecap="round"
            opacity={0.9}
            data-testid="graph-edge"
            data-from={edge.from}
            data-to={edge.to}
            data-from-lane={edge.fromLane}
            data-to-lane={edge.toLane}
            data-dangling={edge.dangling ? "true" : "false"}
          />
        );
      })}
      {layout.rows.map((node) => {
        const cx = x(node.lane);
        const cy = y(node.row);
        const color = laneColor(node.lane);
        const isHead = headHash === node.hash;
        const isHighlighted = highlightHash === node.hash;
        return (
          <g key={node.hash} data-testid="graph-node" data-hash={node.hash} data-lane={node.lane}>
            {isHighlighted ? (
              <circle cx={cx} cy={cy} r={9} fill="none" stroke={color} strokeWidth={1.5} opacity={0.7} />
            ) : null}
            <circle
              cx={cx}
              cy={cy}
              r={isHead ? 5.5 : 4.5}
              fill={isHead ? color : "#0d1117"}
              stroke={color}
              strokeWidth={2}
            />
            {isHead ? <circle cx={cx} cy={cy} r={2} fill="#0d1117" /> : null}
          </g>
        );
      })}
    </svg>
  );
});
