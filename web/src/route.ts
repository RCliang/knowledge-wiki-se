/** Where in the app the reader is, kept in the URL after `#` so that it survives a reload and can be
 * shared. */

export type TabKey = 'wiki' | 'query' | 'conflicts' | 'runs' | 'history' | 'settings' | 'setup' | 'overview' | 'demo';

/** The pre-built samples a reader can browse without a model, by id. `engineering` is the Chinese
 * order-service corpus with its conflict audit; `reading` is a set of English reading notes. */
export const DEMO_SAMPLES = ['engineering', 'reading'] as const;
export type DemoSample = (typeof DEMO_SAMPLES)[number];

export interface Route {
  tab: TabKey;
  /** What the page has selected: a wiki page's path, a run's id or a commit's sha. */
  param?: string;
  /** Which pre-built sample the demo page shows. Left out of the address, it is the sample written
   * in the language on show, so that the same link opens the sample each reader reads. */
  sample?: DemoSample;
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

function isSample(part: string): part is DemoSample {
  return (DEMO_SAMPLES as readonly string[]).includes(part);
}

/** The route written in a URL's hash, or null when it holds none this app knows. */
export function parseRoute(hash: string): Route | null {
  const [name, ...rest] = hash.replace(/^#/, '').split('/').filter((part) => part !== '');
  if (name === 'entity' && rest.length === 1) return { tab: 'wiki', param: `entities/${decode(rest[0])}.md` };
  if (!name || !TABS.includes(name as TabKey)) return null;
  const tab = name as TabKey;
  // `#/demo/reading/entities/x.md` names the sample the page is from; no page is named as a sample.
  if (tab === 'demo' && rest.length > 0 && isSample(decode(rest[0]))) {
    const [sample, ...path] = rest;
    return path.length
      ? { tab, sample: decode(sample) as DemoSample, param: path.map(decode).join('/') }
      : { tab, sample: decode(sample) as DemoSample };
  }
  return SELECTABLE[tab] && rest.length > 0 ? { tab, param: rest.map(decode).join('/') } : { tab };
}

/** The hash that holds a route. */
export function formatRoute(route: Route): string {
  const param =
    route.param && SELECTABLE[route.tab]
      ? `/${route.param.split('/').map(encodeURIComponent).join('/')}`
      : '';
  const sample = route.tab === 'demo' && route.sample ? `/${route.sample}` : '';
  return `#/${route.tab}${sample}${param}`;
}
