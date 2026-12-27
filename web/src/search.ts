import type { RuleRef, SearchHit } from './api';
import { escapeRegExp } from './locate';

export interface HitGroup {
  path: string;
  hits: SearchHit[];
  /** The rule references among these hits: the lines that are a current issue's place, as the
   * service named them. Absent from an older service or a static sample. */
  ruleRefs: RuleRef[];
}

/** Search hits page by page, the pages with the most hits first, each with the rule references that
 * stand among its lines. */
export function groupHits(hits: SearchHit[], ruleRefs: RuleRef[] = []): HitGroup[] {
  const groups = new Map<string, SearchHit[]>();
  for (const hit of hits) groups.set(hit.path, [...(groups.get(hit.path) ?? []), hit]);
  return [...groups.entries()]
    .map(([path, pageHits]) => ({ path, hits: pageHits, ruleRefs: ruleRefs.filter((ref) => ref.path === path) }))
    .sort((a, b) => b.hits.length - a.hits.length || a.path.localeCompare(b.path));
}

/** The issues standing at a line of a group, when that line is one of their places. */
export function rulesAt(group: HitGroup, line: number): string[] {
  return group.ruleRefs.find((ref) => ref.line === line)?.issue_ids ?? [];
}

/** The words a search was made of: the service looks for lines that hold all of them. */
export function termsOf(query: string): string[] {
  return query.trim().toLowerCase().split(/\s+/).filter(Boolean);
}

export interface MarkedText {
  text: string;
  /** True when this part is one of the search terms. */
  match: boolean;
}

/** A text cut at its search terms, so a viewer can set off the parts that were searched for. */
export function markTerms(text: string, terms: string[]): MarkedText[] {
  const wanted = [...new Set(terms)].sort((a, b) => b.length - a.length);
  if (wanted.length === 0) return [{ text, match: false }];
  const parts = text.split(new RegExp(`(${wanted.map(escapeRegExp).join('|')})`, 'gi'));
  return parts.map((part) => ({ text: part, match: wanted.includes(part.toLowerCase()) }));
}

const DRAWN_SEPARATELY = /\[\[[^\]]*\]\]|\[source:[^\]]*\]/g;

/** What a markdown line says without what the page draws some other way: list markers, links,
 * citations. Of the text that remains, the longest run is what to look for on the page. */
export function plainLine(line: string): string {
  return line
    .replace(DRAWN_SEPARATELY, '\u0000')
    .split('\u0000')
    .map((piece) => piece.replace(/^\s*(?:[-*+]|\d+\.|>|#+)\s*/, '').replace(/^\||\|$/g, '').trim())
    .reduce((longest, piece) => (piece.length > longest.length ? piece : longest), '');
}

const bare = (text: string): string => text.replace(/[\s*_`~|]/g, '');

/** Whether a block of the rendered page is where a markdown line ended up. */
export function isBlockOf(block: string, line: string): boolean {
  const wanted = bare(plainLine(line));
  return wanted.length >= 2 && bare(block).includes(wanted);
}
