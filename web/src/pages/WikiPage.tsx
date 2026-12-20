import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Layout, LayoutHeader, LayoutContent, LayoutPanel } from '@astryxdesign/core/Layout';
import { Drawer, DrawerHeader } from '@astryxdesign/core/Drawer';
import { VStack, HStack, StackItem } from '@astryxdesign/core/Stack';
import { Heading } from '@astryxdesign/core/Heading';
import { Text } from '@astryxdesign/core/Text';
import { Badge } from '@astryxdesign/core/Badge';
import { Button } from '@astryxdesign/core/Button';
import { TextInput } from '@astryxdesign/core/TextInput';
import { Card } from '@astryxdesign/core/Card';
import { Section } from '@astryxdesign/core/Section';
import { List, ListItem } from '@astryxdesign/core/List';
import { Divider } from '@astryxdesign/core/Divider';
import { Banner } from '@astryxdesign/core/Banner';
import { Collapsible } from '@astryxdesign/core/Collapsible';
import { EmptyState } from '@astryxdesign/core/EmptyState';
import { ProgressBar } from '@astryxdesign/core/ProgressBar';
import { Spinner } from '@astryxdesign/core/Spinner';
import { useToast } from '@astryxdesign/core/Toast';
import { useAnimator } from '@astryxdesign/core/hooks';
import { Icon } from '@astryxdesign/core/Icon';
import {
  BookOpenIcon,
  ExclamationTriangleIcon,
  MagnifyingGlassIcon,
  ArrowPathIcon,
  DocumentTextIcon,
  ArrowTopRightOnSquareIcon,
  CpuChipIcon,
} from '@heroicons/react/24/outline';
import {
  api,
  type SearchHit,
  type SearchResult,
  type SourceRef,
  type WikiGraph,
  type WikiPageData,
  type WikiTree,
} from '../api';
import { WikiMarkdown, type PageFocus } from '../components/WikiMarkdown';
import { MiniGraph } from '../components/MiniGraph';
import { citationQuote } from '../locate';
import { FULL_GRAPH_MAX, findPages, hub, neighbourhood } from '../graph';
import { groupHits, markTerms, termsOf } from '../search';

const GROUP_LABELS: Record<string, string> = {
  root: '根目录导航',
  entities: '核心实体 (entities)',
  relations: '关系映射 (relations)',
  metrics: '指标与基线 (metrics)',
  open_questions: '待澄清问题 (open_questions)',
};

/** Pages opened before keep what was loaded for them, the most recent this many. */
const KEPT_PAGES = 60;

function remember<K, V>(store: Map<K, V>, key: K, value: V): void {
  store.delete(key);
  store.set(key, value);
  if (store.size > KEPT_PAGES) store.delete(store.keys().next().value as K);
}

interface SearchState {
  query: string;
  result?: SearchResult;
  error?: string;
}

export function WikiPage({
  isHidden = false,
  selectedPath,
  onSelectPath,
  onOpenSource,
  onGoToBuilds,
  wikiVersion,
  library = api,
  isDemo = false,
}: {
  /** Shown as hidden rather than unmounted when another page is open, so nothing here is lost. */
  isHidden?: boolean;
  /** The page to show. Its path is in the address, so `onSelectPath` changes that too. */
  selectedPath: string;
  onSelectPath: (path: string, replace?: boolean) => void;
  onOpenSource: (source: SourceRef) => void;
  onGoToBuilds: () => void;
  /** Changes whenever this app saw the wiki published or rolled back. */
  wikiVersion: number;
  library?: Pick<typeof api, 'getWikiTree' | 'getWikiRevision' | 'getWikiPage' | 'getWikiGraph' | 'searchWiki'>;
  isDemo?: boolean;
}) {
  const showToast = useToast();
  const [tree, setTree] = useState<WikiTree | null>(null);
  const [treeError, setTreeError] = useState<string | null>(null);
  const [page, setPage] = useState<WikiPageData | null>(null);
  // Every graph that arrives is kept in `cache`; the state only makes the page show it.
  const [, setGraph] = useState<WikiGraph | null>(null);
  const [graphPending, setGraphPending] = useState(true);
  const [failed, setFailed] = useState<{ path: string; message: string } | null>(null);
  // What was loaded for pages already opened, and for the graphs shown around them.
  const cache = useRef({ pages: new Map<string, WikiPageData>(), graphs: new Map<string, WikiGraph>() });
  const seenPage = useRef(false);
  const [entityFilter, setEntityFilter] = useState<string>('');
  const [showAllTypes, setShowAllTypes] = useState(false);
  const [hops, setHops] = useState<number>(1);
  const [focus, setFocus] = useState<(PageFocus & { path: string }) | null>(null);

  // --- the table of contents ---------------------------------------------------------------------
  // The revision of what is on show, and the one being loaded for it meanwhile.
  const shownRevision = useRef<string | null>(null);
  const loadingRevision = useRef<string | null>(null);
  // Read on opening, on Refresh, and whenever the wiki turned out to have changed. What was loaded for
  // the wiki before is dropped only once the new table of contents is in: a read that fails leaves the
  // page as it was, and the page on show is then asked for again only by the new table of contents.
  const loadTree = useCallback(async () => {
    try {
      const next = await library.getWikiTree();
      cache.current.pages.clear();
      cache.current.graphs.clear();
      setTreeError(null);
      setTree(next);
    } catch (err) {
      setTreeError(err instanceof Error ? err.message : String(err));
      loadingRevision.current = null; // let the next check ask for the tree again
    }
  }, []);

  // Loaded once, and again on Refresh. It is also read again when the wiki turned out to have changed.
  useEffect(() => {
    loadTree();
  }, [loadTree]);

  useEffect(() => {
    shownRevision.current = tree?.revision ?? null;
    loadingRevision.current = null;
  }, [tree]);

  const checkRevision = useCallback(async () => {
    try {
      const { revision } = await library.getWikiRevision();
      // Once per change: a second signal that arrives while the new wiki is still loading changes nothing.
      if (shownRevision.current !== null && shownRevision.current !== revision && loadingRevision.current !== revision) {
        loadingRevision.current = revision;
        loadTree();
      }
    } catch {
      // not told this time: the next check asks again
    }
  }, [loadTree]);

  // A build of this app published a new wiki, or a rollback replaced it.
  const versionAtStart = useRef(wikiVersion);
  useEffect(() => {
    if (wikiVersion !== versionAtStart.current) checkRevision();
  }, [wikiVersion, checkRevision]);

  // Back on this page, or back to the window: the wiki may have changed meanwhile, from the command
  // line or on the Feishu schedule.
  useEffect(() => {
    if (isHidden) return;
    checkRevision();
    window.addEventListener('focus', checkRevision);
    return () => window.removeEventListener('focus', checkRevision);
  }, [isHidden, checkRevision]);

  const allPages = useMemo(() => (tree ? tree.groups.flatMap((g) => g.pages) : []), [tree]);
  const paths = useMemo(() => allPages.map((p) => p.path), [allPages]);
  const known = paths.includes(selectedPath);

  // --- the page and the graph around it ----------------------------------------------------------
  useEffect(() => {
    if (!tree || !known) return;
    let cancelled = false;
    const now = cache.current;
    if (!now.pages.has(selectedPath)) {
      setFailed(null);
      library
        .getWikiPage(selectedPath)
        .then((data) => {
          if (cancelled) return;
          remember(now.pages, selectedPath, data);
          seenPage.current = true;
          setPage(data);
        })
        .catch((err: Error) => {
          if (!cancelled) setFailed({ path: selectedPath, message: err.message });
        });
    }
    if (!now.graphs.has(`${selectedPath}|${hops}`)) {
      setGraphPending(true);
      library
        .getWikiGraph({ center: selectedPath, hops })
        .then((data) => {
          if (cancelled) return;
          remember(now.graphs, `${selectedPath}|${hops}`, data);
          setGraph(data);
        })
        .catch(() => {
          // the page reads well without its graph
        })
        .finally(() => {
          if (!cancelled) setGraphPending(false);
        });
    }
    return () => {
      cancelled = true;
    };
  }, [tree, known, selectedPath, hops]);

  // The page is gone, from a link that predates a rebuild or an address saved earlier: the first page
  // is opened in its place, without adding to the browser's history. It waits until this page is the
  // one on show: a rollback made on another page must not pull the reader over to here.
  useEffect(() => {
    if (isHidden || !tree || paths.length === 0 || known) return;
    const preferred = paths.includes('_index.md') ? '_index.md' : paths[0];
    onSelectPath(preferred, true);
    if (seenPage.current) showToast({ body: `「${selectedPath}」不在知识库里，已打开 ${preferred}` });
    // showToast only reports, and would re-run this on every render if it were listed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isHidden, tree, paths, known, selectedPath, onSelectPath]);

  const cachedPage = known ? cache.current.pages.get(selectedPath) : undefined;
  const shown = cachedPage ?? page;
  // The page asked for is on its way, and the one before it is still on show.
  const stale =
    known && cachedPage === undefined && shown !== undefined && failed?.path !== selectedPath;
  const cachedGraph = known ? cache.current.graphs.get(`${selectedPath}|${hops}`) : undefined;

  // What is on show while a page loads is the page before it: kept, set back, and not to be clicked.
  const articleRef = useRef<HTMLDivElement | null>(null);
  const sideRef = useRef<HTMLDivElement | null>(null);
  const articleMotion = useAnimator(articleRef);
  const sideMotion = useAnimator(sideRef);
  useEffect(() => {
    articleMotion.animate({ opacity: stale ? 0.55 : 1 });
    sideMotion.animate({ opacity: stale ? 0.55 : 1 });
  }, [stale, articleMotion, sideMotion]);

  // A page opened through a search hit is scrolled to the hit instead, by the page itself.
  const contentRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (focus !== null && focus.path === shown?.path) return;
    contentRef.current?.scrollTo({ top: 0 });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown?.path]);

  // A hit stays set off until another page is opened.
  useEffect(() => {
    if (focus !== null && focus.path !== selectedPath) setFocus(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedPath]);

  // --- search ------------------------------------------------------------------------------------
  const [searchQuery, setSearchQuery] = useState('');
  const [search, setSearch] = useState<SearchState | null>(null);
  const searchSerial = useRef(0);
  const searchTimer = useRef<number | undefined>(undefined);

  const runSearch = useCallback(async (text: string) => {
    const query = text.trim();
    const serial = ++searchSerial.current;
    if (!query) {
      setSearch(null);
      return;
    }
    try {
      const result = await library.searchWiki(query);
      if (serial === searchSerial.current) setSearch({ query, result });
    } catch (err) {
      if (serial === searchSerial.current)
        setSearch({ query, error: err instanceof Error ? err.message : String(err) });
    }
  }, []);

  // Searched as the reader types, after a short pause. Enter searches at once.
  useEffect(() => {
    if (!searchQuery.trim()) {
      searchSerial.current += 1;
      setSearch(null);
      return;
    }
    searchTimer.current = window.setTimeout(() => runSearch(searchQuery), 250);
    return () => window.clearTimeout(searchTimer.current);
  }, [searchQuery, runSearch]);

  const groups = search?.result ? groupHits(search.result.hits) : [];
  const listed = new Set(groups.map((group) => group.path));
  const byPath = useMemo(() => new Map(allPages.map((p) => [p.path, p])), [allPages]);
  /** A page's name and, when it differs, the slug it is linked by. */
  const titleOf = (path: string) => {
    const found = byPath.get(path);
    return found && found.name !== found.slug ? `${found.name} (${found.slug})` : (found?.name ?? path);
  };
  const others = search?.result ? search.result.pages.filter((path) => !listed.has(path)) : [];
  const terms = termsOf(search?.query ?? '');

  const openHit = (hit: SearchHit) => {
    onSelectPath(hit.path);
    setFocus({ path: hit.path, line: hit.line, text: hit.text });
  };

  // --- the tree ----------------------------------------------------------------------------------
  const entityTypes = useMemo(() => {
    const types = new Set<string>();
    allPages.forEach((p) => {
      if (p.entity_type) types.add(p.entity_type);
    });
    return Array.from(types).sort();
  }, [allPages]);

  const resolveSlugToPath = useCallback(
    (slug: string) => {
      const entityPath = `entities/${slug}.md`;
      const match =
        allPages.find((p) => p.path === entityPath) ??
        allPages.find((p) => p.slug === slug || p.path === slug || p.path === `${slug}.md`);
      if (match) onSelectPath(match.path);
      else showToast({ body: `知识库里还没有「${slug}」这个页面` });
    },
    [allPages, onSelectPath],
  );

  const filteredGroups = useMemo(() => {
    if (!tree) return [];
    return tree.groups
      .map((g) => ({
        ...g,
        pages: g.pages.filter((p) => !entityFilter || p.entity_type === entityFilter),
      }))
      .filter((g) => g.pages.length > 0);
  }, [tree, entityFilter]);

  const aliases = useMemo(() => {
    const raw = shown?.frontmatter?.aliases;
    return Array.isArray(raw) ? raw.map(String) : [];
  }, [shown]);

  const entityType = useMemo(() => {
    const meta = shown?.frontmatter?.metadata as Record<string, unknown> | undefined;
    if (meta && typeof meta.type === 'string') return meta.type;
    if (typeof shown?.frontmatter?.type === 'string') return shown.frontmatter.type;
    return null;
  }, [shown]);

  // --- the graph of the whole wiki ---------------------------------------------------------------
  const [fullGraphOpen, setFullGraphOpen] = useState(false);
  const [fullGraph, setFullGraph] = useState<WikiGraph | null>(null);
  const [graphQuery, setGraphQuery] = useState('');
  const [graphFocus, setGraphFocus] = useState<string | null>(null);
  const [graphHops, setGraphHops] = useState(2);

  useEffect(() => {
    if (!fullGraphOpen) return;
    let cancelled = false;
    library
      .getWikiGraph({ entity_type: entityFilter || undefined })
      .then((g) => {
        if (!cancelled) setFullGraph(g);
      })
      .catch(() => {
        // the message is the same as an empty graph: nothing to draw
      });
    return () => {
      cancelled = true;
    };
  }, [fullGraphOpen, entityFilter]);

  // Each time it opens, the view starts from the page on show, not from where it was left.
  useEffect(() => {
    if (!fullGraphOpen) return;
    setGraphFocus(null);
    setGraphQuery('');
  }, [fullGraphOpen]);

  const isNode = (id: string | null | undefined): id is string =>
    id !== null && id !== undefined && !!fullGraph?.nodes.some((node) => node.id === id);
  // What was asked for, else the page on show, else the best-connected page.
  const shownPath = shown?.path ?? null;
  // What was asked for, else the page on show, else the best-connected page.
  const centre = isNode(graphFocus) ? graphFocus : isNode(shownPath) ? shownPath : hub(fullGraph);
  const around = neighbourhood(fullGraph, centre ?? '', graphHops, FULL_GRAPH_MAX);
  const pageMatches = findPages(allPages, graphQuery, 8);

  const openFixed = (path: string, label: string) => {
    if (tree && !paths.includes(path)) showToast({ body: `${label}还没有生成` });
    else onSelectPath(path);
  };

  const empty = tree !== null && tree.count === 0;

  return (
    <>
    <Layout
      hidden={isHidden}
      height="fill"
      defaultHasDividers
      header={
        <LayoutHeader padding={3} hasDivider>
          <HStack hAlign="between" vAlign="center" gap={3}>
            <HStack gap={2} vAlign="center">
              <Heading level={2}>{isDemo ? "示例知识库 · 只读" : "知识库浏览与图谱"}</Heading>
              {tree && <Badge label={`${tree.count} 页`} variant="yellow" />}
            </HStack>
            <HStack gap={2} vAlign="center">
              <Button
                label="总目录 (_index)"
                variant={selectedPath === '_index.md' ? 'primary' : 'secondary'}
                size="sm"
                icon={<Icon icon={BookOpenIcon} size="sm" />}
                onClick={() => openFixed('_index.md', '总目录')}
              />
              <Button
                label="风险清单 (escalations)"
                variant={selectedPath === 'escalations.md' ? 'primary' : 'secondary'}
                size="sm"
                icon={<Icon icon={ExclamationTriangleIcon} size="sm" />}
                onClick={() => openFixed('escalations.md', '风险清单')}
              />
              <Button
                label="刷新"
                variant="ghost"
                size="sm"
                icon={<Icon icon={ArrowPathIcon} size="sm" />}
                onClick={() => loadTree()}
              />
            </HStack>
          </HStack>
        </LayoutHeader>
      }
      start={
        <LayoutPanel width={280} hasDivider padding={3} label="知识库目录">
          <VStack gap={3}>
            <TextInput
              label="检索知识库"
              isLabelHidden
              placeholder="按标题、别名或正文检索..."
              value={searchQuery}
              onChange={setSearchQuery}
              onEnter={() => {
                window.clearTimeout(searchTimer.current);
                runSearch(searchQuery);
              }}
              startIcon={<Icon icon={MagnifyingGlassIcon} size="sm" />}
              hasClear
              size="sm"
            />
            {search !== null && (
              <VStack gap={2}>
                <HStack hAlign="between" vAlign="center">
                  <Text type="label" weight="semibold" size="sm">
                    搜索结果
                  </Text>
                  {search.result && <Badge label={search.result.pages.length} variant="neutral" />}
                </HStack>
                {search.error && (
                  <Banner
                    status="error"
                    title="搜索失败"
                    description={search.error}
                    isDismissable
                    onDismiss={() => setSearch(null)}
                  />
                )}
                {search.result && search.result.pages.length === 0 && (
                  <Text size="sm" color="secondary">
                    没有找到「{search.query}」。
                  </Text>
                )}
                {search.result && search.result.truncated && (
                  <Text size="sm" color="secondary">
                    命中较多，只列出前 {search.result.hits.length} 行。
                  </Text>
                )}
                {groups.map((group) => (
                  <VStack key={group.path} gap={0.5}>
                    <Button
                      label={titleOf(group.path)}
                      variant="ghost"
                      size="sm"
                      width="100%"
                      endContent={<Badge label={group.hits.length} variant="neutral" />}
                      onClick={() => onSelectPath(group.path)}
                    />
                    <List density="compact">
                      {group.hits.map((hit) => (
                        <ListItem
                          key={`${hit.path}:${hit.line}`}
                          label={
                            <Text size="sm" maxLines={2}>
                              {markTerms(hit.text, terms).map((part, index) =>
                                part.match ? (
                                  <Text key={index} weight="semibold" color="accent">
                                    {part.text}
                                  </Text>
                                ) : (
                                  part.text
                                ),
                              )}
                            </Text>
                          }
                          description={`第 ${hit.line} 行`}
                          onClick={() => openHit(hit)}
                        />
                      ))}
                    </List>
                  </VStack>
                ))}
                {others.length > 0 && (
                  <VStack gap={1}>
                    <Text size="sm" color="secondary">
                      名称或路径匹配
                    </Text>
                    {others.map((path) => (
                      <Button
                        key={path}
                        label={titleOf(path)}
                        variant="ghost"
                        size="sm"
                        width="100%"
                        onClick={() => onSelectPath(path)}
                      />
                    ))}
                  </VStack>
                )}
              </VStack>
            )}
            {search === null && entityTypes.length > 0 && (
              <HStack gap={1} wrap="wrap">
                <Button
                  label="全部"
                  size="sm"
                  variant={entityFilter === '' ? 'primary' : 'ghost'}
                  onClick={() => setEntityFilter('')}
                />
                {(showAllTypes ? entityTypes : entityTypes.slice(0, 6)).map((et) => (
                  <Button
                    key={et}
                    label={et}
                    size="sm"
                    variant={entityFilter === et ? 'primary' : 'ghost'}
                    onClick={() => setEntityFilter(entityFilter === et ? '' : et)}
                  />
                ))}
                {entityTypes.length > 6 && (
                  <Button
                    label={showAllTypes ? '收起' : `+${entityTypes.length - 6} 类型`}
                    size="sm"
                    variant="secondary"
                    onClick={() => setShowAllTypes((v) => !v)}
                  />
                )}
              </HStack>
            )}
            {search === null && <Divider />}
            {tree === null && !treeError && (
              <HStack hAlign="center" padding={4}>
                <Spinner size="sm" label="加载目录..." />
              </HStack>
            )}
            {tree === null && treeError && (
              <VStack gap={2}>
                <Text size="sm" color="secondary">
                  目录加载失败：{treeError}
                </Text>
                <Button label="重试" size="sm" variant="secondary" onClick={loadTree} />
              </VStack>
            )}
            {empty && (
              <EmptyState
                title="目录为空"
                description="构建完成后，知识库的目录会显示在这里。"
                isCompact
              />
            )}
            {search === null &&
              !empty &&
              filteredGroups.map((group) => (
                <Collapsible
                  key={group.name}
                  defaultIsOpen
                  trigger={
                    <HStack gap={1.5} vAlign="center">
                      <Text type="label" weight="semibold" size="sm">
                        {GROUP_LABELS[group.name] || group.name}
                      </Text>
                      <Badge label={group.pages.length} variant="neutral" />
                    </HStack>
                  }>
                  <VStack gap={0.5} paddingBlockStart={1}>
                    {group.pages.map((p) => (
                      <Button
                        key={p.path}
                        label={p.slug}
                        variant={selectedPath === p.path ? 'primary' : 'ghost'}
                        size="sm"
                        width="100%"
                        endContent={p.entity_type ? <Badge label={p.entity_type} variant="yellow" /> : undefined}
                        onClick={() => onSelectPath(p.path)}
                      />
                    ))}
                  </VStack>
                </Collapsible>
              ))}
            {search === null && !empty && tree !== null && filteredGroups.length === 0 && (
              <EmptyState
                title="没有匹配的页面"
                description="清空类型筛选可以恢复目录。"
                isCompact
              />
            )}
          </VStack>
        </LayoutPanel>
      }
      content={
        <LayoutContent padding={5} ref={contentRef}>
          <VStack gap={4} maxWidth={860}>
            {isDemo && <Banner status="info" title="预构建的研发示例"
              description="可以直接检索、阅读和查看原文，无需连接模型。"
              endContent={<Button label="创建自己的知识库" onClick={onGoToBuilds} />} />}
            {treeError && <Banner status="error" title="目录加载失败" description={treeError} />}
            {failed && failed.path === selectedPath && (
              <Banner status="error" title="页面加载失败" description={failed.message} />
            )}
            {stale && <ProgressBar label="正在读取页面" isIndeterminate isLabelHidden />}

            {tree === null && !treeError && (
              <HStack hAlign="center" padding={6}>
                <Spinner label="正在读取知识库..." />
              </HStack>
            )}

            {empty && (
              <EmptyState
                icon={<Icon icon={BookOpenIcon} size="lg" />}
                title="还没有知识库"
                description="先上传文档并构建一次，目录和页面就会出现在这里。用命令行的话，依次执行 python -m kwiki preprocess 和 python -m kwiki build。"
                actions={
                  <Button
                    label="去上传文档并构建"
                    variant="primary"
                    icon={<Icon icon={CpuChipIcon} size="sm" />}
                    onClick={onGoToBuilds}
                  />
                }
              />
            )}

            {known && !shown && failed?.path !== selectedPath && (
              <HStack hAlign="center" padding={6}>
                <Spinner label="正在读取页面..." />
              </HStack>
            )}

            {known && shown && (
              <VStack ref={articleRef} gap={4} inert={stale}>
                <Card variant="yellow" padding={4}>
                  <VStack gap={2}>
                    <HStack hAlign="between" vAlign="center" wrap="wrap" gap={2}>
                      <Heading level={1}>{String(shown.frontmatter?.name || shown.path)}</Heading>
                      <HStack gap={1.5} wrap="wrap">
                        {entityType && <Badge label={entityType} variant="blue" />}
                        <Badge label={shown.path} variant="neutral" />
                        {shown.conflicts.length > 0 && (
                          <Badge label={`${shown.conflicts.length} 处冲突`} variant="warning" />
                        )}
                      </HStack>
                    </HStack>
                    {typeof shown.frontmatter?.description === 'string' && (
                      <Text color="secondary">{shown.frontmatter.description}</Text>
                    )}
                    {aliases.length > 0 && (
                      <HStack gap={1} wrap="wrap" vAlign="center">
                        <Text size="sm" color="secondary">
                          别名：
                        </Text>
                        {aliases.map((a) => (
                          <Badge key={a} label={a} variant="neutral" />
                        ))}
                      </HStack>
                    )}
                  </VStack>
                </Card>

                <WikiMarkdown
                  markdown={shown.markdown}
                  sources={shown.sources}
                  focus={focus !== null && focus.path === shown.path ? focus : null}
                  onSelectSlug={resolveSlugToPath}
                  onSelectSource={onOpenSource}
                />
              </VStack>
            )}
          </VStack>
        </LayoutContent>
      }
      end={
        <LayoutPanel width={320} hasDivider padding={3} label="关系图谱与溯源">
          <VStack gap={3}>
            <HStack hAlign="between" vAlign="center">
              <Text type="label" weight="semibold" size="sm">
                局部拓扑深度
              </Text>
              <HStack gap={1}>
                <Button
                  label="1 跳"
                  size="sm"
                  variant={hops === 1 ? 'primary' : 'secondary'}
                  onClick={() => setHops(1)}
                />
                <Button
                  label="2 跳"
                  size="sm"
                  variant={hops === 2 ? 'primary' : 'secondary'}
                  onClick={() => setHops(2)}
                />
              </HStack>
            </HStack>

            {graphPending && cachedGraph === undefined && known ? (
              <HStack hAlign="center" padding={6}>
                <Spinner size="sm" label="正在加载图谱..." />
              </HStack>
            ) : (
              <MiniGraph
                graph={cachedGraph ?? null}
                centerId={shown?.path}
                onSelectNode={onSelectPath}
                onExpandFull={() => setFullGraphOpen(true)}
                height={240}
              />
            )}

            <VStack ref={sideRef} gap={3} inert={stale}>
              {shown && (
                <>
                  <Section variant="muted" padding={3}>
                    <VStack gap={2}>
                      <HStack hAlign="between" vAlign="center">
                        <Text type="label" weight="semibold" size="sm">
                          引用源文档
                        </Text>
                        <Badge label={shown.sources.length} variant="blue" />
                      </HStack>
                      {shown.sources.length === 0 && (
                        <Text size="sm" color="secondary">
                          本页暂无 `[source:]` 引用。
                        </Text>
                      )}
                      {shown.sources.map((src) => (
                        <HStack key={src.doc_slug} hAlign="between" vAlign="center" gap={1}>
                          <StackItem size="fill">
                            <Button
                              label={src.title || src.doc_slug}
                              variant="ghost"
                              size="sm"
                              width="100%"
                              icon={<Icon icon={DocumentTextIcon} size="sm" />}
                              onClick={() =>
                                // The viewer is pointed at the first place this page cites the document.
                                onOpenSource({ ...src, quote: citationQuote(shown.markdown, src.doc_slug) })
                              }
                            />
                          </StackItem>
                          {src.url && (
                            <Button
                              label="飞书原文"
                              isIconOnly
                              variant="ghost"
                              size="sm"
                              href={src.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              icon={<Icon icon={ArrowTopRightOnSquareIcon} size="sm" />}
                            />
                          )}
                        </HStack>
                      ))}
                    </VStack>
                  </Section>

                  <Section variant="muted" padding={3}>
                    <VStack gap={2}>
                      <HStack hAlign="between" vAlign="center">
                        <Text type="label" weight="semibold" size="sm">
                          反向链接 (Backlinks)
                        </Text>
                        <Badge label={shown.backlinks.length} variant="neutral" />
                      </HStack>
                      {shown.backlinks.length === 0 ? (
                        <Text size="sm" color="secondary">
                          暂无其他页面链接到本页。
                        </Text>
                      ) : (
                        <HStack gap={1} wrap="wrap">
                          {shown.backlinks.map((bp) => (
                            <Button
                              key={bp}
                              label={bp.replace(/^entities\//, '').replace(/\.md$/, '')}
                              variant="secondary"
                              size="sm"
                              onClick={() => onSelectPath(bp)}
                            />
                          ))}
                        </HStack>
                      )}
                    </VStack>
                  </Section>
                </>
              )}
            </VStack>
          </VStack>
        </LayoutPanel>
      }
    />
    <Drawer
      isOpen={fullGraphOpen}
      onOpenChange={setFullGraphOpen}
      width={760}
      label="全局知识图谱">
      <Layout
        height="fill"
        header={
          <DrawerHeader
            title="全局知识图谱"
            subtitle={entityFilter ? `当前按类型筛选：${entityFilter}` : '搜索一个节点，看它周围的关系'}
            hasDivider
            onOpenChange={setFullGraphOpen}
            endContent={
              <Button
                label="打开此页"
                variant="secondary"
                size="sm"
                isDisabled={centre === null}
                onClick={() => {
                  if (centre !== null) onSelectPath(centre);
                  setFullGraphOpen(false);
                }}
              />
            }
          />
        }
        content={
          <LayoutContent padding={4}>
            <VStack gap={3}>
              <HStack gap={2} wrap="wrap" vAlign="end">
                <StackItem size="fill">
                  <TextInput
                    label="搜索节点"
                    placeholder="按别名、描述或 slug 搜索..."
                    value={graphQuery}
                    onChange={setGraphQuery}
                    startIcon={<Icon icon={MagnifyingGlassIcon} size="sm" />}
                    hasClear
                    size="sm"
                  />
                </StackItem>
                <HStack gap={1} vAlign="center">
                  {[1, 2, 3].map((n) => (
                    <Button
                      key={n}
                      label={`${n} 跳`}
                      size="sm"
                      variant={graphHops === n ? 'primary' : 'secondary'}
                      onClick={() => setGraphHops(n)}
                    />
                  ))}
                </HStack>
              </HStack>

              {graphQuery.trim() !== '' &&
                (pageMatches.length === 0 ? (
                  <Text size="sm" color="secondary">
                    没有匹配的节点。
                  </Text>
                ) : (
                  <List density="compact">
                    {pageMatches.map((p) => (
                      <ListItem
                        key={p.path}
                        label={p.slug}
                        // What a reader knows the page by: its aliases, then what it says it is about.
                        description={[...p.aliases, p.description].filter(Boolean).join(' · ') || p.path}
                        endContent={p.entity_type ? <Badge label={p.entity_type} variant="yellow" /> : undefined}
                        onClick={() => {
                          setGraphFocus(p.path);
                          setGraphQuery('');
                        }}
                      />
                    ))}
                  </List>
                ))}

              {around && (
                <VStack gap={1}>
                  <Text size="sm" color="secondary">
                    {`以「${titleOf(centre ?? '')}」为中心，显示 ${around.nodes.length} / 共 ${around.total} 个节点`}
                  </Text>
                  {around.total > around.nodes.length && (
                    <Text size="sm" color="secondary">
                      按距离取了最近的 {around.nodes.length} 个；减少跳数可以看全。
                    </Text>
                  )}
                </VStack>
              )}

              <MiniGraph
                graph={around}
                centerId={centre ?? undefined}
                maxNodes={FULL_GRAPH_MAX}
                height={480}
                title="局部拓扑"
                onSelectNode={setGraphFocus}
              />
            </VStack>
          </LayoutContent>
        }
      />
    </Drawer>
    </>
  );
}
