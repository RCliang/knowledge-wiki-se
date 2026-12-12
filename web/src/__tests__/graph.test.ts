import { describe, expect, it } from 'vitest';
import type { WikiGraph, WikiTreePage } from '../api';
import { ellipseWay, findPages, fitLabel, hub, neighbourhood } from '../graph';

const node = (id: string) => ({ id, slug: id, entity_type: null });
const edge = (source: string, target: string) => ({ source, target });

// a — b — c — d, with e and f hanging off b
const GRAPH: WikiGraph = {
  nodes: ['a', 'b', 'c', 'd', 'e', 'f'].map(node),
  edges: [edge('a', 'b'), edge('b', 'c'), edge('c', 'd'), edge('b', 'e'), edge('b', 'f')],
};
const ids = (graph: WikiGraph | null) => graph?.nodes.map((n) => n.id);

describe('the part of the graph around one node', () => {
  it('is that node first, then what is nearest to it, the best connected first', () => {
    const around = neighbourhood(GRAPH, 'b', 1, 60);
    expect(ids(around)).toEqual(['b', 'c', 'a', 'e', 'f']);
    expect(around?.edges).toEqual([edge('a', 'b'), edge('b', 'c'), edge('b', 'e'), edge('b', 'f')]);
    expect(around?.total).toBe(5);
  });

  it('reaches further with more hops', () => {
    expect(ids(neighbourhood(GRAPH, 'b', 2, 60))).toEqual(['b', 'c', 'a', 'e', 'f', 'd']);
    expect(ids(neighbourhood(GRAPH, 'b', 0, 60))).toEqual(['b']);
    expect(ids(neighbourhood(GRAPH, 'd', 1, 60))).toEqual(['d', 'c']);
  });

  it('is cut to what was asked for, and says how much was left out', () => {
    const around = neighbourhood(GRAPH, 'b', 1, 3);
    expect(ids(around)).toEqual(['b', 'c', 'a']);
    expect(around?.edges).toEqual([edge('a', 'b'), edge('b', 'c')]); // only what joins the nodes kept
    expect(around?.total).toBe(5);
  });

  it('is not there without a center, or without a graph', () => {
    expect(neighbourhood(GRAPH, 'nowhere', 1, 60)).toBeNull();
    expect(neighbourhood(null, 'a', 1, 60)).toBeNull();
  });
});

describe('where to start when nothing names a center', () => {
  it('is the node with the most links', () => {
    expect(hub(GRAPH)).toBe('b');
    expect(hub({ nodes: [node('x')], edges: [] })).toBe('x');
    expect(hub({ nodes: [], edges: [] })).toBeNull();
    expect(hub(null)).toBeNull();
  });
});

describe('finding a node by what it goes by', () => {
  // A page's name is its slug; what a reader would call it is in its aliases and its description.
  const page = (slug: string, about: string, aliases: string[] = []): WikiTreePage => ({
    path: slug === '_index' ? '_index.md' : `entities/${slug}.md`,
    slug,
    name: slug,
    aliases,
    description: about,
    entity_type: null,
  });
  const pages: WikiTreePage[] = [
    page('order-service', '订单核心服务：下单、状态机与履约', ['OMS', '订单中心']),
    page('order-cli', '下单工具的命令行用法'),
    page('order-flow', '核心订单流程说明'),
    page('gateway', '支付网关：回调与重试', ['支付']),
    page('_index', ''),
  ];
  const found = (query: string, limit = 8) => findPages(pages, query, limit).map((each) => each.slug);

  it('matches the slug, an alias and the description, whatever the case', () => {
    expect(found('OMS')).toEqual(['order-service']);
    expect(found('订单中心')).toEqual(['order-service']);
    expect(found('ORDER-CLI')).toEqual(['order-cli']);
    expect(found('支付')).toEqual(['gateway']);
    expect(found('zzz')).toEqual([]);
    expect(found('   ')).toEqual([]);
  });

  it('puts the closest matches first', () => {
    // An alias that begins with the text outranks a description that holds it.
    expect(found('订单')).toEqual(['order-service', 'order-flow']);
    // A description that begins with the text outranks one that holds it further in.
    expect(found('下单')).toEqual(['order-cli', 'order-service']);
  });

  it('keeps to the number asked for, ties going by path', () => {
    expect(found('order')).toEqual(['order-cli', 'order-flow', 'order-service']);
    expect(found('order', 1)).toEqual(['order-cli']);
  });
});

describe('a node name in the drawing', () => {
  const width = (label: string, size = 10) =>
    [...label].reduce((sum, letter) => sum + (letter.charCodeAt(0) >= 0x2e7f ? size : 5.6), 0);

  it('is written in full where it is room for it, and cut with an ellipsis where it is not', () => {
    // Twenty letters are 112 pixels: room for them on a small graph, not on a crowded ring.
    expect(fitLabel('order-timeout-policy', 226)).toBe('order-timeout-policy');
    expect(fitLabel('order-timeout-policy', 112)).toBe('order-timeout-policy');
    expect(fitLabel('order-timeout-policy', 80)).toBe('order-timeout…');
    expect(fitLabel('order-timeout-policy', 1000)).toBe('order-timeout-policy');
  });

  it('never comes out wider than the room', () => {
    for (const room of [10, 60, 101, 112, 113, 240]) expect(width(fitLabel('order-timeout-policy', room))).toBeLessThanOrEqual(room);
    for (const room of [10, 60, 101, 113]) expect(width(fitLabel('order-timeout-policy', room, 11.5), 11.5)).toBeLessThanOrEqual(room);
  });

  it('counts a wide letter for what it takes', () => {
    // Eight of these are 80 pixels where eight ordinary ones are 45.
    expect(fitLabel('支付服务超时策略', 79)).toBe('支付服务超时…');
    expect(fitLabel('abcdefgh', 79)).toBe('abcdefgh');
    expect(fitLabel('支付服务超时策略', 80)).toBe('支付服务超时策略');
  });

  it('is only an ellipsis where not one letter fits', () => {
    expect(fitLabel('order-timeout-policy', 5)).toBe('…');
  });
});

describe('the way around an ellipse', () => {
  it('is that of a circle when both of its half-axes are equal', () => {
    expect(ellipseWay(10, 10)).toBeCloseTo(2 * Math.PI * 10, 5);
  });

  it('lies between the circle of the short axis and that of the long one', () => {
    const way = ellipseWay(300, 200);
    expect(way).toBeGreaterThan(2 * Math.PI * 200);
    expect(way).toBeLessThan(2 * Math.PI * 300);
  });
});
