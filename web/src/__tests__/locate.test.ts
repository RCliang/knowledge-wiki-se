import { describe, expect, it } from 'vitest';
import { citationQuote, findLines, locateQuote } from '../locate';

const DESIGN = [
  '# 订单服务设计',
  '',
  '订单服务是交易链路的核心服务。',
  '## 超时策略',
  '创建订单接口的读超时为 3s，整条链路的预算是 800ms。',
  '支付回调失败后最多重试 5 次，间隔 2s。',
  '## 容量',
  '日常峰值约 1200 QPS，大促按 3 倍容量预估。',
];

describe('finding the passage a sentence was written from', () => {
  it('points at the line holding the specifics, whatever the wording around them', () => {
    const sentence = '创建订单接口的读超时为 **3 秒**，整条链路的预算是 800ms。[source: design | as-of: unknown]';
    expect(locateQuote(DESIGN, sentence)).toMatchObject({ line: 5, from: 5, to: 5 });
  });

  it('names a term to search for that is in the document', () => {
    expect(locateQuote(DESIGN, '整条链路的预算是 800ms。').keyword).toBe('800');
  });

  it('says so when the sentence is about something the document does not say', () => {
    // It shares a common word with two lines, and nothing else.
    const elsewhere = locateQuote(DESIGN, '库存服务的降级开关尚未上线。[source: stock | as-of: unknown]');
    expect(elsewhere.line).toBeNull();
    expect(elsewhere.keyword).toBe('服务'); // the word it does share is what a search can find
  });

  it('does not read a number inside a longer one, or point at a place that lacks it', () => {
    expect(locateQuote(DESIGN, '峰值 1200 QPS').line).toBe(8);
    // "20" is not in "1200"; "超时" is on two neighbouring lines, and is still all the passage holds.
    expect(locateQuote(DESIGN, '超时 20').line).toBeNull();
  });

  it('finds nothing in an empty document or an empty sentence', () => {
    expect(locateQuote([], '超时 3s')).toEqual({ line: null, from: 0, to: 0, keyword: '' });
    expect(locateQuote(DESIGN, '[source: design | as-of: unknown]').line).toBeNull();
  });
});

describe('the plain search beside it', () => {
  it('finds the lines holding the text, whatever the case', () => {
    expect(findLines('超时 3s\n别的\n超时 5s\n', '超时')).toEqual([1, 3]);
    expect(findLines('Redis 集群\n', 'redis')).toEqual([1]);
    expect(findLines('Redis 集群\n', '  ')).toEqual([]);
  });
});

describe('the sentence that cites a document', () => {
  const page = [
    '## 指标',
    '- 创建订单接口的读超时为 3s。[source: design-order-v2 | as-of: 2026-04-01]',
    '- 另一条口径。[source: minutes | as-of: 2026-04-03]',
    '补充说明见 [source: minutes-part2]。',
  ].join('\n');

  it('is the first line with its citation, without the list marker', () => {
    expect(citationQuote(page, 'design-order-v2')).toBe(
      '创建订单接口的读超时为 3s。[source: design-order-v2 | as-of: 2026-04-01]',
    );
    expect(citationQuote(page, 'minutes')).toBe('另一条口径。[source: minutes | as-of: 2026-04-03]');
  });

  it('is not there when the page cites no such document', () => {
    expect(citationQuote(page, 'prd')).toBeUndefined();
    expect(citationQuote(page, 'design')).toBeUndefined(); // only part of another document's slug
  });
});
