import { useCallback, useEffect, useState } from 'react';
import { Layout, LayoutHeader, LayoutContent } from '@astryxdesign/core/Layout';
import { VStack, HStack } from '@astryxdesign/core/Stack';
import { Grid } from '@astryxdesign/core/Grid';
import { Heading } from '@astryxdesign/core/Heading';
import { Text } from '@astryxdesign/core/Text';
import { Card } from '@astryxdesign/core/Card';
import { Section } from '@astryxdesign/core/Section';
import { Button } from '@astryxdesign/core/Button';
import { Badge } from '@astryxdesign/core/Badge';
import { Banner } from '@astryxdesign/core/Banner';
import { EmptyState } from '@astryxdesign/core/EmptyState';
import { Spinner } from '@astryxdesign/core/Spinner';
import { Divider } from '@astryxdesign/core/Divider';
import { Icon } from '@astryxdesign/core/Icon';
import {
  ArrowPathIcon,
  DocumentTextIcon,
  ArrowTopRightOnSquareIcon,
  BookOpenIcon,
  CheckCircleIcon,
} from '@heroicons/react/24/outline';
import { api, type ConflictsResponse, type SourceRef } from '../api';
import { WikiMarkdown } from '../components/WikiMarkdown';

export function ConflictsPage({
  isHidden = false,
  onJumpToPath,
  onJumpToSlug,
  onOpenSource,
}: {
  /** Shown as hidden rather than unmounted when another page is open, so nothing here is lost. */
  isHidden?: boolean;
  onJumpToPath: (path: string) => void;
  onJumpToSlug: (slug: string) => void;
  onOpenSource: (source: SourceRef) => void;
}) {
  const [data, setData] = useState<ConflictsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await api.getConflicts());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const affectedPages = data ? new Set(data.items.map((i) => i.path)).size : 0;

  return (
    <Layout
      hidden={isHidden}
      height="fill"
      defaultHasDividers
      header={
        <LayoutHeader padding={3} hasDivider>
          <HStack hAlign="between" vAlign="center">
            <HStack gap={2} vAlign="center">
              <Heading level={2}>冲突与风险中心</Heading>
              {data && <Badge label={`${data.count} 处 CONFLICT`} variant={data.count > 0 ? 'warning' : 'success'} />}
            </HStack>
            <Button
              label="刷新"
              variant="ghost"
              size="sm"
              icon={<Icon icon={ArrowPathIcon} size="sm" />}
              onClick={load}
            />
          </HStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent padding={5}>
          <VStack gap={5} maxWidth={1080}>
            {error && <Banner status="error" title="加载冲突清单失败" description={error} />}
            {loading && (
              <HStack hAlign="center" padding={6}>
                <Spinner label="正在扫描全库 CONFLICT 与风险项..." />
              </HStack>
            )}

            {!loading && data && (
              <>
                <Grid columns={{ minWidth: 220, max: 3 }} gap={3}>
                  <Card variant="yellow" padding={4}>
                    <VStack gap={1}>
                      <Text size="sm" color="secondary">
                        自动检出的跨文档冲突
                      </Text>
                      <Heading level={2}>{data.count}</Heading>
                      <Text size="2xs" color="secondary">
                        保留双口径与出处，绝不替团队盲选一边
                      </Text>
                    </VStack>
                  </Card>
                  <Card variant="default" padding={4}>
                    <VStack gap={1}>
                      <Text size="sm" color="secondary">
                        涉及知识库页面
                      </Text>
                      <Heading level={2}>{affectedPages}</Heading>
                      <Text size="2xs" color="secondary">
                        点击下方卡片可直接定位实体页与原文档
                      </Text>
                    </VStack>
                  </Card>
                  <Card variant="default" padding={4}>
                    <VStack gap={1}>
                      <Text size="sm" color="secondary">
                        风险清单 (escalations.md)
                      </Text>
                      <Heading level={2}>{data.escalations ? '已生成' : '暂无'}</Heading>
                      <Text size="2xs" color="secondary">
                        按 P0 / P1 优先级汇总阻塞项与架构隐患
                      </Text>
                    </VStack>
                  </Card>
                </Grid>

                <Section variant="section" padding={4}>
                  <VStack gap={3}>
                    <HStack hAlign="between" vAlign="center">
                      <Heading level={3}>跨文档口径冲突明细（CONFLICT）</Heading>
                      <Badge label={data.count} variant={data.count > 0 ? 'warning' : 'success'} />
                    </HStack>
                    {data.items.length === 0 ? (
                      <EmptyState
                        icon={<Icon icon={CheckCircleIcon} size="lg" />}
                        title="当前未发现跨文档口径冲突"
                        description="知识库所有实体与指标陈述均保持一致。"
                        isCompact
                      />
                    ) : (
                      <VStack gap={3}>
                        {data.items.map((item, idx) => (
                          <Banner
                            key={`${item.path}-${item.line}-${idx}`}
                            status="warning"
                            title={`${item.slug}${item.entity_type ? ` (${item.entity_type})` : ''} · 第 ${item.line} 行`}
                            description={item.text}
                            endContent={
                              <Button
                                label="查看页面"
                                variant="secondary"
                                size="sm"
                                icon={<Icon icon={BookOpenIcon} size="sm" />}
                                onClick={() => onJumpToPath(item.path)}
                              />
                            }>
                            {item.sources.length > 0 && (
                              <HStack gap={1.5} wrap="wrap" paddingBlockStart={2}>
                                {item.sources.map((src) => (
                                  <HStack key={src.doc_slug} gap={0.5} vAlign="center">
                                    <Button
                                      label={src.title || src.doc_slug}
                                      variant="secondary"
                                      size="sm"
                                      icon={<Icon icon={DocumentTextIcon} size="sm" />}
                                      onClick={() => onOpenSource({ ...src, quote: item.text })}
                                    />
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
                              </HStack>
                            )}
                          </Banner>
                        ))}
                      </VStack>
                    )}
                  </VStack>
                </Section>

                {data.escalations && (
                  <>
                    <Divider />
                    <Section variant="section" padding={4}>
                      <VStack gap={3}>
                        <HStack hAlign="between" vAlign="center">
                          <Heading level={3}>优先级风险清单（escalations.md）</Heading>
                          <Button
                            label="在知识库中打开"
                            variant="ghost"
                            size="sm"
                            onClick={() => onJumpToPath('escalations.md')}
                          />
                        </HStack>
                        <WikiMarkdown
                          markdown={data.escalations}
                          onSelectSlug={onJumpToSlug}
                          onSelectSource={onOpenSource}
                        />
                      </VStack>
                    </Section>
                  </>
                )}
              </>
            )}
          </VStack>
        </LayoutContent>
      }
    />
  );
}
