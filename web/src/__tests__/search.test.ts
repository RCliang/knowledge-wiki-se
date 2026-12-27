import { describe, expect, it } from 'vitest';
import type { RuleRef, SearchHit } from '../api';
import { groupHits, isBlockOf, markTerms, plainLine, rulesAt, termsOf } from '../search';

const hit = (path: string, line: number, text = `line ${line}`): SearchHit => ({ path, line, text });

describe('search hits page by page', () => {
  it('puts the pages with the most hits first, then in the order of their paths', () => {
    const groups = groupHits([hit('b.md', 1), hit('a.md', 4), hit('c.md', 9), hit('a.md', 2)]);
    expect(groups.map((group) => group.path)).toEqual(['a.md', 'b.md', 'c.md']);
    expect(groups[0].hits.map((each) => each.line)).toEqual([4, 2]); // as they came
    expect(groupHits([])).toEqual([]);
  });

  it('carries each page the rule references that stand among its lines, and none from elsewhere', () => {
    const refs: RuleRef[] = [
      { path: 'a.md', line: 2, issue_ids: ['one'] }, { path: 'z.md', line: 7, issue_ids: ['elsewhere'] },
      { path: 'b.md', line: 1, issue_ids: ['two', 'three'] },
    ];
    const groups = groupHits([hit('b.md', 1), hit('a.md', 4), hit('a.md', 2)], refs);
    expect(groups.map((group) => group.ruleRefs)).toEqual([[{ path: 'a.md', line: 2, issue_ids: ['one'] }],
      [{ path: 'b.md', line: 1, issue_ids: ['two', 'three'] }]]);
    // the issues are the service's, in its order
    expect(rulesAt(groups[0], 2)).toEqual(['one']);
    expect(rulesAt(groups[0], 4)).toEqual([]); // a hit where no rule stands
    expect(rulesAt(groups[1], 1)).toEqual(['two', 'three']);
  });

  it('has no rule references to carry when the service sent none', () => {
    const [group] = groupHits([hit('a.md', 1)]);
    expect(group.ruleRefs).toEqual([]);
    expect(rulesAt(group, 1)).toEqual([]);
  });
});

describe('the words a search is made of', () => {
  it('splits on blanks and pays no regard to case', () => {
    expect(termsOf('  订单   超时 ')).toEqual(['订单', '超时']);
    expect(termsOf('ReadTimeout 3s')).toEqual(['readtimeout', '3s']);
    expect(termsOf(' \t ')).toEqual([]);
  });
});

describe('setting off the words that were searched for', () => {
  const parts = (text: string, terms: string[]) =>
    markTerms(text, terms).map((part) => (part.match ? `[${part.text}]` : part.text)).join('');

  it('marks each term, whatever its case', () => {
    expect(parts('创建订单接口的读超时', ['订单', '超时'])).toBe('创建[订单]接口的读[超时]');
    expect(parts('Redis 与 redis', ['redis'])).toBe('[Redis] 与 [redis]');
  });

  it('takes the longer of two terms that start alike', () => {
    expect(parts('xaby', ['a', 'ab'])).toBe('x[ab]y');
  });

  it('takes a term as it is written, signs included', () => {
    expect(parts('f(x) (y)', ['('])).toBe('f[(]x) [(]y)');
    expect(parts('a.c abc', ['a.c'])).toBe('[a.c] abc');
  });

  it('marks nothing when there is no term', () => {
    expect(markTerms('plain', [])).toEqual([{ text: 'plain', match: false }]);
  });
});

describe('what a markdown line says', () => {
  it('is the text without the list marker and the citation', () => {
    expect(plainLine('- 创建订单接口的读超时为 **3s**，整条链路预算 800ms。[source: design | as-of: 2026-04-01]')).toBe(
      '创建订单接口的读超时为 **3s**，整条链路预算 800ms。',
    );
    expect(plainLine('## 当前概览')).toBe('当前概览');
    expect(plainLine('1. 第一步')).toBe('第一步');
    expect(plainLine('> 引用的话')).toBe('引用的话');
  });

  it('is what stands beside a link, when the line starts with one', () => {
    expect(plainLine('- [[acme]] — Acme 服务档案与超时口径')).toBe('— Acme 服务档案与超时口径');
    expect(plainLine('- [source: only-a-citation | as-of: 2026-04-01]')).toBe('');
  });

  it('is the whole row of a table, bars included', () => {
    expect(plainLine('| 读超时 | 3s |')).toBe('读超时 | 3s');
  });
});

describe('whether a block of the page is where a line ended up', () => {
  const line = '- 创建订单接口的读超时为 **3s**，整条链路预算 800ms。[source: design | as-of: 2026-04-01]';

  it('is, when the block says what the line says: the emphasis is gone and the citation is a button', () => {
    expect(isBlockOf('创建订单接口的读超时为 3s，整条链路预算 800ms。design · 2026-04-01', line)).toBe(true);
  });

  it('is not, when the block says something else', () => {
    expect(isBlockOf('• 支付回调失败后最多重试 5 次。', line)).toBe(false);
    expect(isBlockOf('anything', '- [source: only-a-citation]')).toBe(false); // nothing to go by
  });

  it('is, for each cell of the row it is part of', () => {
    expect(isBlockOf('读超时3s', '| 读超时 | 3s |')).toBe(true);
    expect(isBlockOf('重试3s', '| 读超时 | 3s |')).toBe(false);
  });
});
