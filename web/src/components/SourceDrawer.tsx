import { useEffect, useMemo, useRef, useState } from 'react';
import { Drawer, DrawerHeader } from '@astryxdesign/core/Drawer';
import { Layout, LayoutContent } from '@astryxdesign/core/Layout';
import { VStack, HStack, StackItem } from '@astryxdesign/core/Stack';
import { Grid } from '@astryxdesign/core/Grid';
import { CodeBlock } from '@astryxdesign/core/CodeBlock';
import { Banner } from '@astryxdesign/core/Banner';
import { Button } from '@astryxdesign/core/Button';
import { Badge } from '@astryxdesign/core/Badge';
import { Spinner } from '@astryxdesign/core/Spinner';
import { Text } from '@astryxdesign/core/Text';
import { TextInput } from '@astryxdesign/core/TextInput';
import { Section } from '@astryxdesign/core/Section';
import { Icon } from '@astryxdesign/core/Icon';
import {
  ArrowTopRightOnSquareIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  MagnifyingGlassIcon,
} from '@heroicons/react/24/outline';
import { api, type SourceRef } from '../api';
import { findLines, locateQuote, revealWhenRendered } from '../locate';

export function SourceDrawer({
  source,
  onClose,
}: {
  source: SourceRef | null;
  onClose: () => void;
}) {
  return (
    <Drawer
      isOpen={source !== null}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      width={560}
      label={source ? `源文档：${source.title}` : '源文档预览'}>
      <Layout
        height="fill"
        header={
          <DrawerHeader
            title={source?.title || source?.doc_slug || '源文档'}
            subtitle={source ? `slug: ${source.doc_slug}${source.revision_id ? ` · rev ${source.revision_id}` : ''}` : undefined}
            hasDivider
            onOpenChange={(open) => {
              if (!open) onClose();
            }}
            endContent={
              source?.url ? (
                <Button
                  label="在飞书中打开"
                  variant="secondary"
                  size="sm"
                  href={source.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  icon={<Icon icon={ArrowTopRightOnSquareIcon} size="sm" />}
                />
              ) : undefined
            }
          />
        }
        content={
          <LayoutContent padding={4}>
            <SourceReader source={source} />
          </LayoutContent>
        }
      />
    </Drawer>
  );
}

export function SourceReader({source, compact=false}: {source: SourceRef | null; compact?: boolean}) {
  const [text, setText] = useState<string>('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // What is searched: what the user typed ("" once they clear it), or, until they type, the term to fall
  // back on when the sentence could not be located.
  const [typed, setTyped] = useState<string | null>(null);
  const [current, setCurrent] = useState(0);
  const codeRef = useRef<HTMLPreElement | null>(null);

  useEffect(() => {
    if (!source) return;
    let cancelled = false;
    const opened = source;
    setLoading(true);
    setError(null);
    setText('');
    setTyped(null);
    setCurrent(0);
    api
      .getSourceDoc(opened.doc_slug, opened.run_id, opened.demo)
      .then((res) => {
        if (!cancelled) setText(res.text);
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [source]);

  const quote = source?.quote;
  const located = useMemo(
    () => {
      const line = source?.source_line;
      if (line && quote && text.split('\n')[line-1]?.includes(quote)) {
        return {line, from: line, to: line, keyword: ''};
      }
      return text && quote ? locateQuote(text.split('\n'), quote) : null;
    }, [text, quote, source?.source_line],
  );
  const search = typed ?? (located && located.line === null ? located.keyword : '');
  const matches = useMemo(() => (text ? findLines(text, search) : []), [text, search]);
  const page = Math.min(current, Math.max(matches.length - 1, 0));
  // What is highlighted and brought into view: the search hit being stepped through, else the located passage.
  const target = matches.length ? matches[page] : (located?.line ?? null);
  const highlight = matches.length
    ? matches
    : located?.line
      ? Array.from({ length: located.to - located.from + 1 }, (_, i) => located.from + i)
      : undefined;

  useEffect(() => {
    if (target === null) return;
    return revealWhenRendered(() => codeRef.current, target);
  }, [target]);

  const step = (by: number) => setCurrent((c) => (page + by + matches.length) % matches.length);
  const passage = located?.line ? text.split('\n').slice(located.from - 1, located.to).join('\n') : '';
  const lines = located?.line
    ? located.from === located.to
      ? `第 ${located.from} 行`
      : `第 ${located.from}–${located.to} 行`
    : '';

  return (
    <VStack gap={3}>
      {source && !compact && (
        <HStack gap={2} wrap="wrap" vAlign="center">
          <Badge label={source.doc_slug} variant="blue" />
          {source.run_id && <Badge label={`snapshot: ${source.run_id.slice(0, 8)}`} variant="neutral" />}
        </HStack>
      )}

      {quote && !compact && (
        <Grid columns={{ minWidth: 220, max: 2 }} gap={3}>
          <Section variant="muted" padding={3}>
            <VStack gap={1}>
              <Text type="label" size="sm" color="secondary">
                Wiki 原句
              </Text>
              <Text size="sm">{quote}</Text>
            </VStack>
          </Section>
          <Section variant="muted" padding={3}>
            <VStack gap={1}>
              <Text type="label" size="sm" color="secondary">
                {located?.line ? `原文对应段落（${lines}，按关键词匹配）` : '原文对应段落'}
              </Text>
              {loading && <Spinner size="sm" />}
              {!loading && located?.line && <Text size="sm">{passage}</Text>}
              {!loading && !located?.line && !error && (
                <Text size="sm" color="secondary">
                  未能在原文中定位这句转述。
                  {search ? `已按关键词“${search}”高亮，可用下方搜索框继续查找。` : '可用下方搜索框查找。'}
                </Text>
              )}
            </VStack>
          </Section>
        </Grid>
      )}

      {compact && !loading && !error && (
        <Section variant="muted" padding={3}>
          <VStack gap={1}>
            <Text size="sm" color="secondary">{lines || '未准确定位，请手动搜索'}{lines && (source?.approximate ? ' · 数值匹配' :
              source?.source_line && text.split('\n')[source.source_line-1]?.includes(quote || '') ? ' · 原文引文' : ' · 关键词近似匹配')}</Text>
            {located?.line && <Text weight="semibold">{text.split('\n')[located.line - 1]}</Text>}
          </VStack>
        </Section>
      )}
      <HStack gap={2} vAlign="end" wrap="wrap">
        <StackItem size="fill">
          <TextInput
            label="在原文中搜索"
            isLabelHidden
            placeholder="搜索原文..."
            value={search}
            onChange={(value) => {
              setTyped(value);
              setCurrent(0);
            }}
            startIcon={<Icon icon={MagnifyingGlassIcon} size="sm" />}
            hasClear
            size="sm"
          />
        </StackItem>
        {matches.length > 0 && (
          <HStack gap={1} vAlign="center">
            <Button
              label="上一处"
              isIconOnly
              variant="ghost"
              size="sm"
              icon={<Icon icon={ChevronLeftIcon} size="sm" />}
              onClick={() => step(-1)}
            />
            <Text size="sm" color="secondary" hasTabularNumbers>
              {page + 1}/{matches.length}
            </Text>
            <Button
              label="下一处"
              isIconOnly
              variant="ghost"
              size="sm"
              icon={<Icon icon={ChevronRightIcon} size="sm" />}
              onClick={() => step(1)}
            />
          </HStack>
        )}
      </HStack>
      {!loading && text && search.trim() && matches.length === 0 && (
        <Text size="sm" color="secondary">
          原文中没有找到“{search.trim()}”。
        </Text>
      )}

      {loading && (
        <HStack hAlign="center" padding={6}>
          <Spinner label="正在加载原始文档..." />
        </HStack>
      )}
      {error && <Banner status="error" title="无法加载原始文档" description={error} />}
      {!loading && !error && text && (
        <CodeBlock
          ref={codeRef}
          code={text}
          language="markdown"
          title={`${source?.doc_slug}.txt`}
          hasLineNumbers
          isWrapped
          width="100%"
          maxHeight={compact ? '32vh' : '60vh'}
          highlightLines={highlight}
        />
      )}
      {!loading && !error && !text && (
        <Text color="secondary">文档内容为空。</Text>
      )}
    </VStack>
  );
}
