// History graph geometry, ported from the prototype's graphSvg(): lanes from lanes.ts, one dot per
// row, edges that travel vertically in the outer lane and curve in/out at the ends.
import type { ChangesetSummary } from "~/lib/api/types";
import { assignStableBranchLanes } from "./lanes";

/** History rows are 56px (DESIGN.md §7.5). */
export const GRAPH_ROW_HEIGHT = 56;
const LANE_X0 = 20;
const LANE_GAP = 18;
const MIN_WIDTH = 64;

/** Lane colours cycle through the status/accent tokens (never new colours). */
export const LANE_COLORS = [
  "var(--accent)",
  "var(--green)",
  "var(--purple)",
  "var(--amber)",
  "var(--red)",
  "var(--accent-2)",
] as const;

export const laneColor = (lane: number) =>
  LANE_COLORS[lane % LANE_COLORS.length] ?? LANE_COLORS[0];

export interface GraphEdgePath {
  d: string;
  lane: number;
  colorIndex: number;
  /** First-parent edges are drawn heavier than merge edges. */
  firstParent: boolean;
}

export interface GraphDot {
  node: string;
  cx: number;
  cy: number;
  lane: number;
  colorIndex: number;
  merge: boolean;
}

export interface GraphGeometry {
  width: number;
  height: number;
  laneCount: number;
  paths: GraphEdgePath[];
  dots: GraphDot[];
}

/**
 * `openEnded`: more history exists below, so edges to parents that aren't loaded yet continue to
 * the bottom of the graph instead of stopping at the node.
 */
export function graphGeometry(
  changesets: readonly ChangesetSummary[],
  opts: {
    rowHeight?: number;
    openEnded?: boolean;
    /** Row index whose inline files drawer is open below it. */
    expandedIndex?: number;
    /** Extra pixel height of the open inline drawer below `expandedIndex`. */
    expandedHeight?: number;
  } = {},
): GraphGeometry {
  const H = opts.rowHeight ?? GRAPH_ROW_HEIGHT;
  const expIdx = opts.expandedIndex ?? -1;
  const expH =
    expIdx >= 0 && (opts.expandedHeight ?? 0) > 0
      ? (opts.expandedHeight ?? 0)
      : 0;
  const { laneByNode, colorIndexByNode, laneCount } = assignStableBranchLanes([
    ...changesets,
  ]);
  const X = (lane: number) => LANE_X0 + lane * LANE_GAP;
  const Y = (i: number) =>
    i * H + H / 2 + (expIdx >= 0 && i > expIdx ? expH : 0);
  const height = changesets.length * H + expH;
  const index = new Map(changesets.map((c, i) => [c.node, i]));
  const paths: GraphEdgePath[] = [];
  const dots: GraphDot[] = [];

  changesets.forEach((c, i) => {
    const lane = laneByNode.get(c.node) ?? 0;
    const nodeColor = colorIndexByNode.get(c.node) ?? lane;
    const x1 = X(lane);
    const y1 = Y(i);
    c.parents.forEach((p, pi) => {
      const j = index.get(p);
      if (j === undefined) {
        if (opts.openEnded && pi === 0)
          paths.push({
            d: `M${x1} ${y1}V${height}`,
            lane,
            colorIndex: nodeColor,
            firstParent: true,
          });
        return;
      }
      const pLane = laneByNode.get(p) ?? 0;
      const parentColor = colorIndexByNode.get(p) ?? pLane;
      const x2 = X(pLane);
      const y2 = Y(j);
      const outer = Math.max(lane, pLane);
      const edgeColor =
        lane > pLane ? nodeColor : pLane > lane ? parentColor : nodeColor;
      const tx = X(outer);
      let d: string;
      if (x1 === x2) {
        d = `M${x1} ${y1}V${y2}`;
      } else if (y2 - y1 <= H) {
        const midY = y1 + (y2 - y1) / 2;
        d = `M${x1} ${y1}C${x1} ${midY} ${x2} ${midY} ${x2} ${y2}`;
      } else {
        const b = Math.min(H * 0.75, (y2 - y1) / 2);
        d = `M${x1} ${y1}`;
        if (x1 !== tx) {
          d += `C${x1} ${y1 + b / 2} ${tx} ${y1 + b / 2} ${tx} ${y1 + b}`;
        }
        d += `V${y2 - (tx !== x2 ? b : 0)}`;
        if (tx !== x2) {
          d += `C${tx} ${y2 - b / 2} ${x2} ${y2 - b / 2} ${x2} ${y2}`;
        }
      }
      paths.push({
        d,
        lane: outer,
        colorIndex: edgeColor,
        firstParent: pi === 0,
      });
    });
    dots.push({
      node: c.node,
      cx: x1,
      cy: y1,
      lane,
      colorIndex: nodeColor,
      merge: c.parents.length > 1,
    });
  });

  return {
    width: Math.max(MIN_WIDTH, X(laneCount - 1) + 14),
    height,
    laneCount,
    paths,
    dots,
  };
}
