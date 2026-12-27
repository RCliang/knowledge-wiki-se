import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Layout, LayoutHeader, LayoutContent } from '@astryxdesign/core/Layout';
import { AdaptivePanel } from '../components/AdaptivePanel';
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
import { useAnimator, useMediaQuery } from '@astryxdesign/core/hooks';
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
  type WikiLibrary,
  type WikiPageData,
  type WikiTree,
} from '../api';
import { DEMO_SAMPLES, type DemoSample } from '../route';
import { useI18n } from '../i18n';
import { WikiMarkdown, type PageFocus, type RuleLine } from '../components/WikiMarkdown';
import { RuleSummary } from '../components/RuleSummary';
import { MiniGraph } from '../components/MiniGraph';
import { citationQuote } from '../locate';
import { FULL_GRAPH_MAX, findPages, hub, neighbourhood } from '../graph';
import { groupHits, markTerms, rulesAt, termsOf } from '../search';

/** Pages opened before keep what was loaded for them, the most recent this many. */
const KEPT_PAGES = 60;

/** A page as it was read, with the reading it belongs to: one whose reading is not the current one
 * is kept for its body, but what it says of the rules is not shown as current. */
interface PageRead {
  data: WikiPageData;
  reading: number;
}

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
  onSelectPath: navigate,
  onOpenSource,
  onGoToBuilds,
  wikiVersion,
  library = api,
  isDemo = false,
  sample,
  onOpenOtherSample,
  onOpenIssue,
  onCheckDocument,
}: {
  /** Shown as hidden rather than unmounted when another page is open, so nothing here is lost. */
  isHidden?: boolean;
  /** The page to show. Its path is in the address, so `onSelectPath` changes that too. */
  selectedPath: string;
  onSelectPath: (path: string, replace?: boolean) => void;
  onOpenSource: (source: SourceRef) => void;
  onGoToBuilds: () => void;
  /** Changes whenever this app saw the wiki published or rolled back — or a decision saved. */
  wikiVersion: number;
  library?: WikiLibrary;
  isDemo?: boolean;
  /** Which pre-built sample the demo page shows. */
  sample?: DemoSample;
  /** Given when another pre-built sample can be opened in place of this one. */
  onOpenOtherSample?: (sample: DemoSample) => void;
  /** Opens the record of an issue's decisions, by the route the conflicts page already has. */
  onOpenIssue?: (issueId: string) => void;
  /** Opens the pre-review check for a new document. */
  onCheckDocument?: () => void;
}) {
  const showToast = useToast();
  const { t, locale, describeError } = useI18n();
  const compact = useMediaQuery('(max-width: 76rem)');
  const [panel, setPanel] = useState<'contents' | 'graph' | null>(null);
  const onSelectPath = useCallback((path: string, replace?: boolean) => {
    setPanel(null);
    navigate(path, replace);
  }, [navigate]);
  useEffect(() => { if (isHidden || !compact) setPanel(null); }, [isHidden, compact]);
  // The sample the demo page offers instead of the one on show, when it can offer one.
  const otherSample: DemoSample | null =
    onOpenOtherSample && sample ? (DEMO_SAMPLES.find((one) => one !== sample) ?? null) : null;
  const [tree, setTree] = useState<WikiTree | null>(null);
  const [treeError, setTreeError] = useState<string | null>(null);
  const [page, setPage] = useState<PageRead | null>(null);
  // Every graph that arrives is kept in `cache`; the state only makes the page show it.
  const [, setGraph] = useState<WikiGraph | null>(null);
  const [graphPending, setGraphPending] = useState(true);
  const [failed, setFailed] = useState<{ path: string; message: string } | null>(null);
  // What was loaded for pages already opened, and for the graphs shown around them.
  const cache = useRef({ pages: new Map<string, PageRead>(), graphs: new Map<string, WikiGraph>() });
  const seenPage = useRef(false);
  const [entityFilter, setEntityFilter] = useState<string>('');
  const [showAllTypes, setShowAllTypes] = useState(false);
  const [hops, setHops] = useState<number>(1);
  const [focus, setFocus] = useState<(PageFocus & { path: string }) | null>(null);
  // The issue whose rule the reader asked to see from within the page's body.
  const [located, setLocated] = useState<string | null>(null);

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
      // A search that comes back after a newer one, or after the reader moved on, shows nothing.
      if (serial === searchSerial.current) setSearch({ query, result });
    } catch (err) {
      if (serial === searchSerial.current) setSearch({ query, error: describeError(err) });
    }
  }, [describeError, library]);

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

  // --- the table of contents ---------------------------------------------------------------------
  // The revision of what is on show, the newest decision's number beside it, and the revision
  // being loaded for it meanwhile.
  const shownRevision = useRef<string | null>(null);
  const shownSeq = useRef<number | null>(null);
  const loadingRevision = useRef<string | null>(null);
  // Bumped whenever what a page shows must be read again: the wiki was published or rolled back, or
  // a decision moved under it. A page read before the bump keeps its body but not its word on the rules.
  const [reading, setReading] = useState(0);
  const readAgain = useCallback(() => setReading((n) => n + 1), []);

  // Read on opening, on Refresh, and whenever the wiki turned out to have changed. What was loaded for
  // the wiki before is dropped only once the new table of contents is in: a read that fails leaves the
  // page as it was, and the page on show is then asked for again only by the new table of contents.
  const loadTree = useCallback(async () => {
    try {
      const [next, standing] = await Promise.all([
        library.getWikiTree(),
        library.getWikiRevision().catch(() => null), // an older service, or none reached: the revision alone
      ]);
      cache.current.pages.clear();
      cache.current.graphs.clear();
      setTreeError(null);
      shownRevision.current = next.revision;
      shownSeq.current = standing?.decision_seq ?? null;
      loadingRevision.current = null;
      setTree(next);
      readAgain();
    } catch (err) {
      setTreeError(describeError(err));
      loadingRevision.current = null; // let the next check ask for the tree again
    }
  }, [describeError, library, readAgain]);

  // Loaded once, and again on Refresh. It is also read again when the wiki turned out to have changed.
  useEffect(() => {
    loadTree();
  }, [loadTree]);

  const checkRevision = useCallback(async () => {
    try {
      const standing = await library.getWikiRevision();
      // Once per change: a second signal that arrives while the new wiki is still loading changes nothing.
      if (shownRevision.current !== null && shownRevision.current !== standing.revision && loadingRevision.current !== standing.revision) {
        loadingRevision.current = standing.revision;
        loadTree();
        return;
      }
      // The wiki is where it was, and a decision moved under it — saved here, or in another window:
      // the pages are read again for what they say of the rules, and the search on show is made
      // again. The contents are the contents still, and stay.
      const seq = standing.decision_seq ?? null;
      if (seq !== null && shownSeq.current !== null && seq !== shownSeq.current) {
        shownSeq.current = seq;
        cache.current.pages.clear();
        readAgain();
        runSearch(searchQuery);
      }
    } catch {
      // not told this time: the next check asks again
    }
    // `runSearch` is the search's own and stable for the library; `t` is not listed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadTree, library]);

  // A build of this app published a new wiki, a rollback replaced it, or a decision was saved.
  const versionAtStart = useRef(wikiVersion);
  useEffect(() => {
    if (wikiVersion !== versionAtStart.current) checkRevision();
  }, [wikiVersion, checkRevision]);

  // Back on this page, or back to the window: the wiki — or a decision under it — may have changed
  // meanwhile, from the command line, on the Feishu schedule, or in another window.
  useEffect(() => {
    if (isHidden) return;
    checkRevision();
    const onVisible = () => {
      if (document.visibilityState === 'visible') checkRevision();
    };
    window.addEventListener('focus', checkRevision);
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      window.removeEventListener('focus', checkRevision);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [isHidden, checkRevision]);

  const allPages = useMemo(() => (tree ? tree.groups.flatMap((g) => g.pages) : []), [tree]);
  const paths = useMemo(() => allPages.map((p) => p.path), [allPages]);
  const known = paths.includes(selectedPath);

  // --- the page and the graph around it ----------------------------------------------------------
  useEffect(() => {
    if (!tree || !known) return;
    let cancelled = false;
    const now = cache.current;
    // A page is read when nothing is kept for it, or when what is kept belongs to a reading before
    // the current one. The request that is on its way when the reading moves is let go of: a late
    // answer from before never takes the place of what is read now.
    if (now.pages.get(selectedPath)?.reading !== reading) {
      setFailed(null);
      library
        .getWikiPage(selectedPath)
        .then((data) => {
          if (cancelled) return;
          const read = { data, reading };
          remember(now.pages, selectedPath, read);
          seenPage.current = true;
          setPage(read);
        })
        .catch((err: Error) => {
          if (!cancelled) setFailed({ path: selectedPath, message: describeError(err) });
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
  }, [tree, known, selectedPath, hops, reading, library, describeError]);

  // The page is gone, from a link that predates a rebuild or an address saved earlier: the first page
  // is opened in its place, without adding to the browser's history. It waits until this page is the
  // one on show: a rollback made on another page must not pull the reader over to here.
  useEffect(() => {
    if (isHidden || !tree || paths.length === 0 || known) return;
    const preferred = paths.includes('_index.md') ? '_index.md' : paths[0];
    onSelectPath(preferred, true);
    if (seenPage.current) showToast({ body: t('app.missingPage', { path: selectedPath, opened: preferred }) });
    // showToast only reports, and would re-run this on every render if it were listed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isHidden, tree, paths, known, selectedPath, onSelectPath, t]);

  const cachedPage = known ? cache.current.pages.get(selectedPath) : undefined;
  const read = cachedPage ?? page;
  const shown = read?.data;
  // Whether what is kept for the page on show was read for the reading now on show. Until it is,
  // its body may be shown — it is the page still — but not what it says of the rules.
  const rulesCurrent = read != null && read.reading === reading;
  // The read for the page on show failed: the body kept from before stays, and the rules are said
  // to be unavailable, never guessed.
  const rulesFailed = read != null && !rulesCurrent && failed?.path === selectedPath;
  // The page asked for is on its way, and the one before it is still on show.
  const stale =
    known && cachedPage === undefined && shown !== undefined && failed?.path !== selectedPath;
  const cachedGraph = known ? cache.current.graphs.get(`${selectedPath}|${hops}`) : undefined;

  // The rules of the page on show: the issues the service sent, where they stand in this page's
  // own lines, and the one a search hit led to. None of it from a reading that is not the current one.
  const hasConflicts = !!shown && (shown.conflicts?.length > 0 || shown.markdown.includes('CONFLICT:'));
  const focusId = focus !== null && focus.path === shown?.path ? (focus.issueIds?.[0] ?? null) : null;
  const ruleLines = useMemo<RuleLine[]>(() => {
    const at = new Map<number, Set<string>>();
    if (!shown || !rulesCurrent) return [];
    for (const issue of shown.issues ?? []) {
      for (const place of issue.occurrences ?? []) {
        if (place.path !== shown.path) continue;
        if (!at.has(place.line)) at.set(place.line, new Set());
        at.get(place.line)?.add(issue.issue_id);
      }
    }
    return [...at].map(([line, ids]) => ({ line, issueIds: [...ids] }));
    // `rulesCurrent` is what the reading makes of the page on show.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown, rulesCurrent]);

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

  const groups = search?.result ? groupHits(search.result.hits, search.result.rule_refs) : [];
  const listed = new Set(groups.map((group) => group.path));
  const byPath = useMemo(() => new Map(allPages.map((p) => [p.path, p])), [allPages]);
  /** A page's name and, when it differs, the slug it is linked by. */
  const titleOf = (path: string) => {
    const found = byPath.get(path);
    return found && found.name !== found.slug ? `${found.name} (${found.slug})` : (found?.name ?? path);
  };
  const others = search?.result ? search.result.pages.filter((path) => !listed.has(path)) : [];
  const terms = termsOf(search?.query ?? '');

  /** A hit opens its page at its line; the issues standing at that line are the rules it leads to. */
  const openHit = (hit: SearchHit, issueIds: string[] = []) => {
    onSelectPath(hit.path);
    setLocated(null);
    setFocus({ path: hit.path, line: hit.line, text: hit.text, issueIds });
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
      else
        showToast({
          body: t('wiki.toast.pageMissing', {
            slug: `${t('common.misc.quoteOpen')}${slug}${t('common.misc.quoteClose')}`,
          }),
        });
    },
    [allPages, onSelectPath, t, locale],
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
    if (tree && !paths.includes(path)) showToast({ body: t('wiki.toast.notGenerated', { page: label }) });
    else onSelectPath(path);
  };

  // The names the table of contents gives its groups, in the language on show.
  const groupLabels = useMemo<Record<string, string>>(
    () => ({
      root: t('wiki.toc.group.root'),
      entities: t('wiki.toc.group.entities'),
      relations: t('wiki.toc.group.relations'),
      metrics: t('wiki.toc.group.metrics'),
      open_questions: t('wiki.toc.group.openQuestions'),
    }),
    [t, locale],
  );

  const empty = tree !== null && tree.count === 0;

  return (
    <>
    <Layout
      hidden={isHidden}
      height="fill"
      defaultHasDividers
      header={
        <LayoutHeader padding={3} hasDivider>
          <HStack hAlign="between" vAlign="center" gap={2} wrap="wrap">
            <HStack gap={2} vAlign="center">
              <Heading level={2}>
                {isDemo && sample ? t(`wiki.demo.title.${sample}`) : t('wiki.header.title')}
              </Heading>
              {tree && <Badge label={t('common.count.pages', { n: tree.count })} variant="yellow" />}
            </HStack>
            <HStack gap={2} vAlign="center" wrap="wrap">
              {compact ? (
                <>
                  <Button label={t('wiki.toc.panelTitle')} size="sm" variant="secondary"
                    icon={<Icon icon={MagnifyingGlassIcon} size="sm" />} onClick={() => setPanel('contents')} />
                  <Button label={t('wiki.graph.panelTitle')} size="sm" variant="secondary" onClick={() => setPanel('graph')} />
                </>
              ) : (
                <>
                  <Button
                    label={t('wiki.toc.indexButton')}
                    variant={selectedPath === '_index.md' ? 'primary' : 'secondary'}
                    size="sm"
                    icon={<Icon icon={BookOpenIcon} size="sm" />}
                    onClick={() => openFixed('_index.md', t('wiki.toc.index'))}
                  />
                  <Button
                    label={t('wiki.toc.escalationsButton')}
                    variant={selectedPath === 'escalations.md' ? 'primary' : 'secondary'}
                    size="sm"
                    icon={<Icon icon={ExclamationTriangleIcon} size="sm" />}
                    onClick={() => openFixed('escalations.md', t('wiki.toc.escalations'))}
                  />
                </>
              )}
              <Button
                label={t('common.action.refresh')}
                isIconOnly={compact}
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
        <AdaptivePanel compact={compact} open={panel === 'contents'} onClose={() => setPanel(null)}
          width={280} label={t('wiki.toc.panelTitle')}>
          <VStack gap={3}>
            <TextInput
              label={t('wiki.search.label')}
              isLabelHidden
              placeholder={t('wiki.search.placeholder')}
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
                    {t('wiki.search.results')}
                  </Text>
                  {search.result && <Badge label={search.result.pages.length} variant="neutral" />}
                </HStack>
                {search.error && (
                  <Banner
                    status="error"
                    title={t('wiki.search.failed')}
                    description={search.error}
                    isDismissable
                    onDismiss={() => setSearch(null)}
                  />
                )}
                {search.result && search.result.pages.length === 0 && (
                  <Text size="sm" color="secondary">{t('wiki.search.noMatches', { query: search.query })}</Text>
                )}
                {search.result && search.result.truncated && (
                  <Text size="sm" color="secondary">
                    {t('wiki.search.truncated', { n: search.result.hits.length })}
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
                          description={
                            rulesAt(group, hit.line).length > 0
                              ? `${t('common.misc.line', { n: hit.line })}${t('common.misc.pairSeparator')}${t('wiki.rule.relatedRule')}`
                              : t('common.misc.line', { n: hit.line })
                          }
                          onClick={() => openHit(hit, rulesAt(group, hit.line))}
                        />
                      ))}
                    </List>
                  </VStack>
                ))}
                {others.length > 0 && (
                  <VStack gap={1}>
                    <Text size="sm" color="secondary">
                      {t('wiki.search.nameMatches')}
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
                  label={t('wiki.filter.all')}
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
                    label={showAllTypes ? t('common.action.collapse') : t('wiki.filter.more', { n: entityTypes.length - 6 })}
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
                <Spinner size="sm" label={t('wiki.toc.loading')} />
              </HStack>
            )}
            {tree === null && treeError && (
              <VStack gap={2}>
                <Text size="sm" color="secondary">
                  {t('wiki.toc.loadFailedWithReason', { error: treeError })}
                </Text>
                <Button label={t('common.action.retry')} size="sm" variant="secondary" onClick={loadTree} />
              </VStack>
            )}
            {empty && (
              <EmptyState
                title={t('wiki.toc.emptyTitle')}
                description={t('wiki.toc.emptyBody')}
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
                        {groupLabels[group.name] || group.name}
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
                title={t('wiki.filter.noMatchesTitle')}
                description={t('wiki.filter.noMatchesBody')}
                isCompact
              />
            )}
          </VStack>
        </AdaptivePanel>
      }
      content={
        <LayoutContent padding={5} ref={contentRef}>
          <VStack gap={4} maxWidth={860}>
            {isDemo && (
              <VStack gap={3}>
                <Banner
                  status="info"
                  title={sample ? t(`wiki.demo.banner.title.${sample}`) : ''}
                  description={sample ? t(`wiki.demo.banner.body.${sample}`) : ''}
                />
                {/* The ways out of the sample stand under the banner: on its coloured ground the
                    buttons' own colours do not read. */}
                <HStack gap={2} vAlign="center" wrap="wrap">
                  <Button label={t('wiki.demo.createOwn')} onClick={onGoToBuilds} />
                  {otherSample && onOpenOtherSample && (
                    <Button
                      label={t('wiki.demo.openOther', { sample: t(`wiki.demo.sample.${otherSample}`) })}
                      variant="ghost"
                      onClick={() => onOpenOtherSample(otherSample)}
                    />
                  )}
                </HStack>
              </VStack>
            )}
            {treeError && <Banner status="error" title={t('wiki.toc.loadFailed')} description={treeError} />}
            {failed && failed.path === selectedPath && (
              <Banner status="error" title={t('wiki.page.loadFailed')} description={failed.message} />
            )}
            {stale && <ProgressBar label={t('wiki.page.loading')} isIndeterminate isLabelHidden />}

            {tree === null && !treeError && (
              <HStack hAlign="center" padding={6}>
                <Spinner label={t('wiki.page.loadingWiki')} />
              </HStack>
            )}

            {empty && (
              <EmptyState
                icon={<Icon icon={BookOpenIcon} size="lg" />}
                title={t('wiki.empty.title')}
                description={t('wiki.empty.body')}
                actions={
                  <Button
                    label={t('wiki.empty.action')}
                    variant="primary"
                    icon={<Icon icon={CpuChipIcon} size="sm" />}
                    onClick={onGoToBuilds}
                  />
                }
              />
            )}

            {known && !shown && failed?.path !== selectedPath && (
              <HStack hAlign="center" padding={6}>
                <Spinner label={t('wiki.page.loadingPage')} />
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
                          <Badge label={t('common.count.conflicts', { n: shown.conflicts.length })} variant="warning" />
                        )}
                      </HStack>
                    </HStack>
                    {typeof shown.frontmatter?.description === 'string' && (
                      <Text color="secondary">{shown.frontmatter.description}</Text>
                    )}
                    {aliases.length > 0 && (
                      <HStack gap={1} wrap="wrap" vAlign="center">
                        <Text size="sm" color="secondary">
                          {t('wiki.page.aliases')}
                        </Text>
                        {aliases.map((a) => (
                          <Badge key={a} label={a} variant="neutral" />
                        ))}
                      </HStack>
                    )}
                  </VStack>
                </Card>

                {/* What the rules on this page stand at, under the title and before the body. Shown
                    only for a reading that is current, or to say that the read failed: never a
                    ruling from before a change as if it stood now. The static samples send no
                    issues, and show no summary. */}
                {!isDemo && shown && (rulesCurrent || rulesFailed) && (
                  <RuleSummary
                    issues={rulesCurrent ? shown.issues : undefined}
                    hasConflicts={hasConflicts}
                    focusId={focusId}
                    locateId={located}
                    onRetry={rulesFailed ? readAgain : undefined}
                    onOpenSource={onOpenSource}
                    onOpenIssue={rulesCurrent ? onOpenIssue : undefined}
                    onCheckDocument={rulesCurrent ? onCheckDocument : undefined}
                  />
                )}

                <WikiMarkdown
                  markdown={shown.markdown}
                  sources={shown.sources}
                  focus={focus !== null && focus.path === shown.path ? focus : null}
                  onSelectSlug={resolveSlugToPath}
                  onSelectSource={onOpenSource}
                  ruleLines={ruleLines}
                  onLocateRule={!isDemo && rulesCurrent ? setLocated : undefined}
                />
              </VStack>
            )}
          </VStack>
        </LayoutContent>
      }
      end={
        <AdaptivePanel compact={compact} open={panel === 'graph'} onClose={() => setPanel(null)}
          width={320} side="end" label={t('wiki.graph.panelTitle')}>
          <VStack gap={3}>
            <HStack hAlign="between" vAlign="center">
              <Text type="label" weight="semibold" size="sm">
                {t('wiki.graph.depth')}
              </Text>
              <HStack gap={1}>
                <Button
                  label={t('wiki.graph.hops', { n: 1 })}
                  size="sm"
                  variant={hops === 1 ? 'primary' : 'secondary'}
                  onClick={() => setHops(1)}
                />
                <Button
                  label={t('wiki.graph.hops', { n: 2 })}
                  size="sm"
                  variant={hops === 2 ? 'primary' : 'secondary'}
                  onClick={() => setHops(2)}
                />
              </HStack>
            </HStack>

            {graphPending && cachedGraph === undefined && known ? (
              <HStack hAlign="center" padding={6}>
                <Spinner size="sm" label={t('wiki.graph.loading')} />
              </HStack>
            ) : (
              <MiniGraph
                graph={cachedGraph ?? null}
                centerId={shown?.path}
                onSelectNode={onSelectPath}
                onExpandFull={() => { setPanel(null); setFullGraphOpen(true); }}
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
                          {t('wiki.sources.title')}
                        </Text>
                        <Badge label={shown.sources.length} variant="blue" />
                      </HStack>
                      {shown.sources.length === 0 && (
                        <Text size="sm" color="secondary">
                          {t('wiki.sources.none')}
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
                              onClick={() => {
                                setPanel(null);
                                // The viewer is pointed at the first place this page cites the document.
                                onOpenSource({
                                  ...src,
                                  quote: citationQuote(shown.markdown, src.doc_slug),
                                  // A source read on a sample stays on that sample.
                                  sample,
                                });
                              }}
                            />
                          </StackItem>
                          {src.url && (
                            <Button
                              label={t('common.provider.feishuSource')}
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
                          {t('wiki.backlinks.title')}
                        </Text>
                        <Badge label={shown.backlinks.length} variant="neutral" />
                      </HStack>
                      {shown.backlinks.length === 0 ? (
                        <Text size="sm" color="secondary">
                          {t('wiki.backlinks.none')}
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
        </AdaptivePanel>
      }
    />
    <Drawer
      isOpen={fullGraphOpen}
      onOpenChange={setFullGraphOpen}
      width={760}
      label={t('wiki.graph.fullTitle')}>
      <Layout
        height="fill"
        header={
          <DrawerHeader
            title={t('wiki.graph.fullTitle')}
            subtitle={entityFilter ? t('wiki.graph.filteredSubtitle', { type: entityFilter }) : t('wiki.graph.searchSubtitle')}
            hasDivider
            onOpenChange={setFullGraphOpen}
            endContent={
              <Button
                label={t('wiki.graph.openPage')}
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
                    label={t('wiki.graph.searchNode')}
                    placeholder={t('wiki.graph.searchPlaceholder')}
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
                      label={t('wiki.graph.hops', { n })}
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
                    {t('wiki.graph.noNodeMatches')}
                  </Text>
                ) : (
                  <List density="compact">
                    {pageMatches.map((p) => (
                      <ListItem
                        key={p.path}
                        label={p.slug}
                        // What a reader knows the page by: its aliases, then what it says it is about.
                        description={[...p.aliases, p.description].filter(Boolean).join(t('common.misc.pairSeparator')) || p.path}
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
                    {t('wiki.graph.centreInfo', { centre: titleOf(centre ?? ''), shown: around.nodes.length, total: around.total })}
                  </Text>
                  {around.total > around.nodes.length && (
                    <Text size="sm" color="secondary">
                      {t('wiki.graph.truncatedInfo', { n: around.nodes.length })}
                    </Text>
                  )}
                </VStack>
              )}

              <MiniGraph
                graph={around}
                centerId={centre ?? undefined}
                maxNodes={FULL_GRAPH_MAX}
                height={480}
                title={t('wiki.graph.localTitle')}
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
