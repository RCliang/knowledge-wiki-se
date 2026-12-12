import type { WikiGraph, WikiGraphEdge, WikiGraphNode, WikiTreePage } from './api';

/** The part of the graph around one node: that node first, then what is nearest to it, up to `max`. */
export interface Neighbourhood {
  nodes: WikiGraphNode[];
  edges: WikiGraphEdge[];
  /** How many nodes lie within `hops` of the center, before the cut to `max`. */
  total: number;
}

export const FULL_GRAPH_MAX = 60;

export function neighbourhood(
  graph: WikiGraph | null,
  center: string,
  hops: number,
  max: number,
): Neighbourhood | null {
  if (!graph) return null;
  const byId = new Map(graph.nodes.map((node) => [node.id, node]));
  if (!byId.has(center)) return null;

  const neighbours = new Map<string, string[]>();
  const degree = new Map<string, number>();
  const join = (from: string, to: string) => {
    if (from === to) return;
    neighbours.set(from, [...(neighbours.get(from) ?? []), to]);
    degree.set(from, (degree.get(from) ?? 0) + 1);
  };
  for (const edge of graph.edges) {
    join(edge.source, edge.target);
    join(edge.target, edge.source);
  }

  const level = new Map<string, number>([[center, 0]]);
  let frontier = [center];
  for (let depth = 1; depth <= hops; depth++) {
    const next: string[] = [];
    for (const id of frontier) {
      for (const other of neighbours.get(id) ?? []) {
        if (!level.has(other)) {
          level.set(other, depth);
          next.push(other);
        }
      }
    }
    frontier = next;
  }
  // Nearest first, and among those the best connected first; the order is also the order rings fill.
  const within = [...level.keys()].sort(
    (a, b) =>
      level.get(a)! - level.get(b)! ||
      (degree.get(b) ?? 0) - (degree.get(a) ?? 0) ||
      a.localeCompare(b),
  );
  const kept = new Set(within.slice(0, max));
  return {
    nodes: within.filter((id) => kept.has(id)).map((id) => byId.get(id)!),
    edges: graph.edges.filter((edge) => kept.has(edge.source) && kept.has(edge.target)),
    total: within.length,
  };
}

/** The node with the most links, to start from when nothing else names a center. */
export function hub(graph: WikiGraph | null): string | null {
  if (!graph || graph.nodes.length === 0) return null;
  const degree = new Map<string, number>();
  for (const edge of graph.edges) {
    degree.set(edge.source, (degree.get(edge.source) ?? 0) + 1);
    degree.set(edge.target, (degree.get(edge.target) ?? 0) + 1);
  }
  return graph.nodes.reduce((best, node) =>
    (degree.get(node.id) ?? 0) > (degree.get(best.id) ?? 0) ? node : best,
  ).id;
}

/** The pages that go by the text: it begins their slug or one of their aliases, or is part of an
 * alias or of what the page says it is about. The closest matches come first. */
export function findPages(pages: WikiTreePage[], query: string, limit: number): WikiTreePage[] {
  const needle = query.trim().toLowerCase();
  if (!needle) return [];
  const rank = (page: WikiTreePage): number => {
    const slug = page.slug.toLowerCase();
    const aliases = page.aliases.map((alias) => alias.toLowerCase());
    const about = (page.description ?? '').toLowerCase();
    if (slug.startsWith(needle) || aliases.some((alias) => alias.startsWith(needle))) return 0;
    if (aliases.some((alias) => alias.includes(needle)) || about.startsWith(needle)) return 1;
    return about.includes(needle) ? 2 : slug.includes(needle) ? 3 : -1;
  };
  return pages
    .map((page) => ({ page, rank: rank(page) }))
    .filter((entry) => entry.rank >= 0)
    .sort((a, b) => a.rank - b.rank || a.page.path.localeCompare(b.page.path))
    .slice(0, limit)
    .map((entry) => entry.page);
}

// --- how much of a node's name the drawing has room for ----------------------------------------
const NARROW = 0.56; // in em: the width of an ordinary letter of the font. A wide one (CJK) is a whole em.
const WIDE_FROM = 0x2e7f; // the first code point of the wide letters

/** The way around an ellipse of half-axes `a` and `b`. */
export function ellipseWay(a: number, b: number): number {
  return Math.PI * (3 * (a + b) - Math.sqrt((3 * a + b) * (a + 3 * b)));
}

/** The slug as far as it is `room` pixels wide at font size `size`; what does not fit gives way to an ellipsis. */
export function fitLabel(slug: string, room: number, size = 10): string {
  const letters = [...slug];
  const widthOf = (letter: string) => (letter.charCodeAt(0) >= WIDE_FROM ? size : NARROW * size);
  let used = 0;
  let kept = 0;
  while (kept < letters.length && used + widthOf(letters[kept]) <= room) {
    used += widthOf(letters[kept]);
    kept += 1;
  }
  // One more letter than fits is left out, for the ellipsis in its place.
  return kept === letters.length ? slug : `${letters.slice(0, Math.max(kept - 1, 0)).join('')}…`;
}
