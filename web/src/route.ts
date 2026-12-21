/** Where in the app the reader is, kept in the URL after `#` so that it survives a reload and can be
 * shared. */

export type TabKey = 'wiki' | 'query' | 'conflicts' | 'runs' | 'history' | 'settings' | 'setup' | 'overview' | 'demo';

export interface Route {
  tab: TabKey;
  /** What the page has selected: a wiki page's path, a run's id or a commit's sha. */
  param?: string;
}

export const TABS: TabKey[] = ['wiki', 'query', 'conflicts', 'runs', 'history', 'settings', 'setup', 'overview', 'demo'];

/** The pages that have something to select. The others show all they have. */
const SELECTABLE: Partial<Record<TabKey, true>> = { wiki: true, runs: true, history: true, demo: true, conflicts: true };

export const DEFAULT_WIKI_PATH = '_index.md';
export const DEFAULT_ROUTE: Route = { tab: 'wiki', param: DEFAULT_WIKI_PATH };

function decode(part: string): string {
  try {
    return decodeURIComponent(part);
  } catch {
    return part; // not encoded after all: still something to show
  }
}

/** The route written in a URL's hash, or null when it holds none this app knows. */
export function parseRoute(hash: string): Route | null {
  const [name, ...rest] = hash.replace(/^#/, '').split('/').filter((part) => part !== '');
  if (name === 'entity' && rest.length === 1) return { tab: 'wiki', param: `entities/${decode(rest[0])}.md` };
  if (!name || !TABS.includes(name as TabKey)) return null;
  const tab = name as TabKey;
  return SELECTABLE[tab] && rest.length > 0 ? { tab, param: rest.map(decode).join('/') } : { tab };
}

/** The hash that holds a route. */
export function formatRoute(route: Route): string {
  const param =
    route.param && SELECTABLE[route.tab]
      ? `/${route.param.split('/').map(encodeURIComponent).join('/')}`
      : '';
  return `#/${route.tab}${param}`;
}
