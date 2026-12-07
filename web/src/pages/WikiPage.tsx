import { useCallback, useEffect, useMemo, useState } from 'react';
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
import { Divider } from '@astryxdesign/core/Divider';
import { Banner } from '@astryxdesign/core/Banner';
import { Collapsible } from '@astryxdesign/core/Collapsible';
import { EmptyState } from '@astryxdesign/core/EmptyState';
import { Spinner } from '@astryxdesign/core/Spinner';
import { Icon } from '@astryxdesign/core/Icon';
import {
  BookOpenIcon,
  ExclamationTriangleIcon,
  MagnifyingGlassIcon,
  ArrowPathIcon,
  DocumentTextIcon,
  ArrowTopRightOnSquareIcon,
} from '@heroicons/react/24/outline';
import { api, type SourceRef, type WikiGraph, type WikiPageData, type WikiTree } from '../api';
import { WikiMarkdown } from '../components/WikiMarkdown';
import { MiniGraph } from '../components/MiniGraph';

const GROUP_LABELS: Record<string, string> = {
  root: '根目录导航',
  entities: '核心实体 (entities)',
  relations: '关系映射 (relations)',
  metrics: '指标与基线 (metrics)',
  open_questions: '待澄清问题 (open_questions)',
};

export function WikiPage({
  selectedPath,
  onSelectPath,
  onOpenSource,
}: {
  selectedPath: string;
  onSelectPath: (path: string) => void;
  onOpenSource: (source: SourceRef) => void;
}) {
  const [tree, setTree] = useState<WikiTree | null>(null);
  const [page, setPage] = useState<WikiPageData | null>(null);
  const [graph, setGraph] = useState<WikiGraph | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchHits, setSearchHits] = useState<string[] | null>(null);
  const [entityFilter, setEntityFilter] = useState<string>('');
  const [showAllTypes, setShowAllTypes] = useState(false);
  const [hops, setHops] = useState<number>(1);
  const [fullGraphOpen, setFullGraphOpen] = useState(false);
  const [fullGraph, setFullGraph] = useState<WikiGraph | null>(null);
  const [loadingTree, setLoadingTree] = useState(true);
  const [loadingPage, setLoadingPage] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadTree = useCallback(async () => {
    setLoadingTree(true);
    setError(null);
    try {
      const data = await api.getWikiTree();
      setTree(data);
      const allPaths = data.groups.flatMap((g) => g.pages.map((p) => p.path));
      if (allPaths.length > 0 && (!selectedPath || !allPaths.includes(selectedPath))) {
        const preferred = allPaths.includes('_index.md') ? '_index.md' : allPaths[0];
        onSelectPath(preferred);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingTree(false);
    }
  }, [selectedPath, onSelectPath]);

  useEffect(() => {
    loadTree();
  }, [loadTree]);

  useEffect(() => {
    if (!selectedPath) return;
    let cancelled = false;
    setLoadingPage(true);
    setError(null);
    Promise.all([
      api.getWikiPage(selectedPath),
      api.getWikiGraph({ center: selectedPath, hops }),
    ])
      .then(([p, g]) => {
        if (!cancelled) {
          setPage(p);
          setGraph(g);
        }
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message);
      })
      .finally(() => {
        if (!cancelled) setLoadingPage(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedPath, hops]);

  useEffect(() => {
    if (!fullGraphOpen) return;
    let cancelled = false;
    api
      .getWikiGraph({ entity_type: entityFilter || undefined })
      .then((g) => {
        if (!cancelled) setFullGraph(g);
      })
      .catch(() => {
        // ignore
      });
    return () => {
      cancelled = true;
    };
  }, [fullGraphOpen, entityFilter]);

  const runSearch = async (q: string) => {
    const trimmed = q.trim();
    if (!trimmed) {
      setSearchHits(null);
      return;
    }
    try {
      const res = await api.searchWiki(trimmed);
      setSearchHits(res.pages);
    } catch {
      setSearchHits([]);
    }
  };

  const allPages = useMemo(
    () => (tree ? tree.groups.flatMap((g) => g.pages) : []),
    [tree],
  );

  const entityTypes = useMemo(() => {
    const s = new Set<string>();
    allPages.forEach((p) => {
      if (p.entity_type) s.add(p.entity_type);
    });
    return Array.from(s).sort();
  }, [allPages]);

  const resolveSlugToPath = useCallback(
    (slug: string) => {
      const entityPath = `entities/${slug}.md`;
      if (allPages.some((p) => p.path === entityPath)) {
        onSelectPath(entityPath);
        return;
      }
      const match = allPages.find((p) => p.slug === slug || p.path === slug || p.path === `${slug}.md`);
      if (match) onSelectPath(match.path);
    },
    [allPages, onSelectPath],
  );

  const filteredGroups = useMemo(() => {
    if (!tree) return [];
    const hitSet = searchHits ? new Set(searchHits) : null;
    return tree.groups
      .map((g) => ({
        ...g,
        pages: g.pages.filter((p) => {
          if (hitSet && !hitSet.has(p.path)) return false;
          if (entityFilter && p.entity_type !== entityFilter) return false;
          return true;
        }),
      }))
      .filter((g) => g.pages.length > 0);
  }, [tree, searchHits, entityFilter]);

  const aliases = useMemo(() => {
    const raw = page?.frontmatter?.aliases;
    return Array.isArray(raw) ? raw.map(String) : [];
  }, [page]);

  const entityType = useMemo(() => {
    const meta = page?.frontmatter?.metadata as Record<string, unknown> | undefined;
    if (meta && typeof meta.type === 'string') return meta.type;
    if (typeof page?.frontmatter?.type === 'string') return page.frontmatter.type;
    return null;
  }, [page]);

  return (
    <>
    <Layout
      height="fill"
      defaultHasDividers
      header={
        <LayoutHeader padding={3} hasDivider>
          <HStack hAlign="between" vAlign="center" gap={3}>
            <HStack gap={2} vAlign="center">
              <Heading level={2}>知识库浏览与图谱</Heading>
              {tree && <Badge label={`${tree.count} 页`} variant="yellow" />}
            </HStack>
            <HStack gap={2} vAlign="center">
              <Button
                label="总目录 (_index)"
                variant={selectedPath === '_index.md' ? 'primary' : 'secondary'}
                size="sm"
                icon={<Icon icon={BookOpenIcon} size="sm" />}
                onClick={() => onSelectPath('_index.md')}
              />
              <Button
                label="风险清单 (escalations)"
                variant={selectedPath === 'escalations.md' ? 'primary' : 'secondary'}
                size="sm"
                icon={<Icon icon={ExclamationTriangleIcon} size="sm" />}
                onClick={() => onSelectPath('escalations.md')}
              />
              <Button
                label="刷新"
                variant="ghost"
                size="sm"
                icon={<Icon icon={ArrowPathIcon} size="sm" />}
                onClick={loadTree}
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
              onChange={(val) => {
                setSearchQuery(val);
                if (!val.trim()) setSearchHits(null);
              }}
              onEnter={() => runSearch(searchQuery)}
              startIcon={<Icon icon={MagnifyingGlassIcon} size="sm" />}
              hasClear
              size="sm"
            />
            {entityTypes.length > 0 && (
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
            <Divider />
            {loadingTree && (
              <HStack hAlign="center" padding={4}>
                <Spinner size="sm" label="加载目录..." />
              </HStack>
            )}
            {!loadingTree && filteredGroups.length === 0 && (
              <EmptyState
                title="暂无匹配页面"
                description="请先运行构建流水线，或清空筛选条件。"
                isCompact
              />
            )}
            {filteredGroups.map((group) => (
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
          </VStack>
        </LayoutPanel>
      }
      content={
        <LayoutContent padding={5}>
          <VStack gap={4} maxWidth={860}>
            {error && <Banner status="error" title="加载失败" description={error} />}
            {loadingPage && (
              <HStack hAlign="center" padding={6}>
                <Spinner label="正在读取页面..." />
              </HStack>
            )}
            {!loadingPage && !page && !error && (
              <EmptyState
                title="选择一篇知识库页面"
                description="从左侧目录选择一个实体、指标、关系或总目录开始阅读。"
              />
            )}
            {!loadingPage && page && (
              <>
                <Card variant="yellow" padding={4}>
                  <VStack gap={2}>
                    <HStack hAlign="between" vAlign="center" wrap="wrap" gap={2}>
                      <Heading level={1}>{String(page.frontmatter?.name || page.path)}</Heading>
                      <HStack gap={1.5} wrap="wrap">
                        {entityType && <Badge label={entityType} variant="blue" />}
                        <Badge label={page.path} variant="neutral" />
                        {page.conflicts.length > 0 && (
                          <Badge label={`${page.conflicts.length} 处冲突`} variant="warning" />
                        )}
                      </HStack>
                    </HStack>
                    {typeof page.frontmatter?.description === 'string' && (
                      <Text color="secondary">{page.frontmatter.description}</Text>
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
                  markdown={page.markdown}
                  sources={page.sources}
                  onSelectSlug={resolveSlugToPath}
                  onSelectSource={onOpenSource}
                />
              </>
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

            <MiniGraph
              graph={graph}
              centerId={selectedPath}
              onSelectNode={onSelectPath}
              onExpandFull={() => setFullGraphOpen(true)}
              height={240}
            />

            {page && (
              <>
                <Section variant="muted" padding={3}>
                  <VStack gap={2}>
                    <HStack hAlign="between" vAlign="center">
                      <Text type="label" weight="semibold" size="sm">
                        引用源文档
                      </Text>
                      <Badge label={page.sources.length} variant="blue" />
                    </HStack>
                    {page.sources.length === 0 && (
                      <Text size="sm" color="secondary">
                        本页暂无 `[source:]` 引用。
                      </Text>
                    )}
                    {page.sources.map((src) => (
                      <HStack key={src.doc_slug} hAlign="between" vAlign="center" gap={1}>
                        <StackItem size="fill">
                          <Button
                            label={src.title || src.doc_slug}
                            variant="ghost"
                            size="sm"
                            width="100%"
                            icon={<Icon icon={DocumentTextIcon} size="sm" />}
                            onClick={() => onOpenSource(src)}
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
                      <Badge label={page.backlinks.length} variant="neutral" />
                    </HStack>
                    {page.backlinks.length === 0 ? (
                      <Text size="sm" color="secondary">
                        暂无其他页面链接到本页。
                      </Text>
                    ) : (
                      <HStack gap={1} wrap="wrap">
                        {page.backlinks.map((bp) => (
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
        </LayoutPanel>
      }
    />
    <Drawer
      isOpen={fullGraphOpen}
      onOpenChange={setFullGraphOpen}
      label="全局知识图谱">
      <Layout
        height="fill"
        header={
          <DrawerHeader
            title="全局知识图谱"
            subtitle={entityFilter ? `当前按类型筛选：${entityFilter}` : '点击任意节点跳转至对应 Wiki 页面'}
            hasDivider
            onOpenChange={setFullGraphOpen}
          />
        }
        content={
          <LayoutContent padding={4}>
            <MiniGraph
              graph={fullGraph}
              centerId={selectedPath}
              maxNodes={60}
              height={540}
              title="全库拓扑视图"
              onSelectNode={(path) => {
                onSelectPath(path);
                setFullGraphOpen(false);
              }}
            />
          </LayoutContent>
        }
      />
    </Drawer>
    </>
  );
}
