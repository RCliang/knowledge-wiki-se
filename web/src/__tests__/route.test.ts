import { describe, expect, it } from 'vitest';
import type { Route } from '../route';
import { formatRoute, parseRoute } from '../route';

describe('the route kept in the address', () => {
  it('reads a page of the wiki, a run and a commit', () => {
    expect(parseRoute('#/wiki/entities/acme.md')).toEqual({ tab: 'wiki', param: 'entities/acme.md' });
    expect(parseRoute('#/runs/0f3a9c')).toEqual({ tab: 'runs', param: '0f3a9c' });
    expect(parseRoute('#/history/1b2c3d')).toEqual({ tab: 'history', param: '1b2c3d' });
  });

  it('reads a page that has nothing to select', () => {
    expect(parseRoute('#/query')).toEqual({ tab: 'query' });
    expect(parseRoute('#/settings')).toEqual({ tab: 'settings' });
    expect(parseRoute('#/conflicts')).toEqual({ tab: 'conflicts' });
    expect(parseRoute('#/wiki')).toEqual({ tab: 'wiki' }); // the page on show, whatever it is
  });

  it('is not there when the address holds nothing this app knows', () => {
    for (const address of ['', '#', '#/', '#/nowhere']) expect(parseRoute(address)).toBeNull();
  });

  it('decodes what the path had encoded', () => {
    expect(parseRoute('#/wiki/entities/a%20b.md')).toEqual({ tab: 'wiki', param: 'entities/a b.md' });
    expect(parseRoute('#/wiki/%E0%A4%A')).toEqual({ tab: 'wiki', param: '%E0%A4%A' }); // not encoded after all
  });

  it('writes what it reads, and reads what it writes', () => {
    const routes: Route[] = [
      { tab: 'wiki', param: '_index.md' },
      { tab: 'wiki', param: 'entities/a b/c.md' },
      { tab: 'wiki' },
      { tab: 'runs', param: '0f3a9c' },
      { tab: 'history', param: '1b2c3d' },
      { tab: 'query' },
      { tab: 'conflicts' },
      { tab: 'conflicts', param: 'added/git:abcd1234/issue' },
      { tab: 'conflicts', param: 'preview' },
      { tab: 'settings' },
    ];
    for (const route of routes) expect(parseRoute(formatRoute(route))).toEqual(route);
  });

  it('writes only what a page can select', () => {
    expect(formatRoute({ tab: 'wiki', param: 'entities/a b.md' })).toBe('#/wiki/entities/a%20b.md');
    expect(formatRoute({ tab: 'query', param: 'not written' })).toBe('#/query');
    expect(formatRoute({ tab: 'runs', param: '' })).toBe('#/runs');
  });

  it('names the sample a demo page is from when the address says it, and leaves it to the language when it does not', () => {
    expect(parseRoute('#/demo')).toEqual({ tab: 'demo' });
    expect(parseRoute('#/demo/_index.md')).toEqual({ tab: 'demo', param: '_index.md' }); // the sample of the language on show
    expect(parseRoute('#/demo/reading')).toEqual({ tab: 'demo', sample: 'reading' });
    expect(parseRoute('#/demo/reading/entities/daily-practice.md')).toEqual({ tab: 'demo', sample: 'reading', param: 'entities/daily-practice.md' });
    expect(parseRoute('#/demo/engineering/escalations.md')).toEqual({ tab: 'demo', sample: 'engineering', param: 'escalations.md' });
    expect(parseRoute('#/demo/reading/relations/notes.md')).toEqual({ tab: 'demo', sample: 'reading', param: 'relations/notes.md' });
    for (const route of [
      { tab: 'demo', sample: 'reading', param: 'entities/a b.md' },
      { tab: 'demo', sample: 'engineering' },
    ] as Route[]) expect(parseRoute(formatRoute(route))).toEqual(route);
    expect(formatRoute({ tab: 'demo', param: '_index.md' })).toBe('#/demo/_index.md');
    expect(formatRoute({ tab: 'wiki', param: '_index.md', sample: 'reading' })).toBe('#/wiki/_index.md'); // only the demo page has samples
  });
});
