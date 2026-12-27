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
import { useI18n } from '../i18n';

export function SourceDrawer({
  source,
  onClose,
}: {
  source: SourceRef | null;
  onClose: () => void;
}) {
  const { t } = useI18n();
  return (
    <Drawer
      isOpen={source !== null}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      width={560}
      label={source ? t('source.drawerLabel', { title: source.title }) : t('source.drawerPreview')}>
      <Layout
        height="fill"
        header={
          <DrawerHeader
            title={source?.title || source?.doc_slug || t('source.fallbackTitle')}
            subtitle={
              source
                ? `slug: ${source.doc_slug}${source.revision_id ? `${t('common.misc.pairSeparator')}rev ${source.revision_id}` : ''}`
                : undefined
            }
            hasDivider
            onOpenChange={(open) => {
              if (!open) onClose();
            }}
            endContent={
              source?.url ? (
                <Button
                  label={t('common.provider.openInFeishu')}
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
  const { t, describeError } = useI18n();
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
      .getSourceDoc(opened.doc_slug, opened.run_id, opened.sample)
      .then((res) => {
        if (!cancelled) setText(res.text);
      })
      .catch((err: Error) => {
        if (!cancelled) setError(describeError(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [source]);

  const quote = source?.quote;
  // The line the audit gave for the passage: a number, or nothing when it could not place the passage.
  const given = source?.source_line ?? null;
  const located = useMemo(
    () => {
      if (!text) return null;
      const rows = text.split('\n');
      // An estimated line is pointed at as it stands, and said below to be an estimate; one the
      // document does not have is not a place at all.
      if (given && source?.approximate) {
        return rows[given-1] !== undefined ? {line: given, from: given, to: given, keyword: '', estimated: true} : null;
      }
      if (given && quote && rows[given-1]?.includes(quote)) {
        return { line: given, from: given, to: given, keyword: '', estimated: false };
      }
      const found = quote ? locateQuote(rows, quote) : null;
      return found ? { ...found, estimated: false } : null;
    }, [text, quote, given, source?.approximate],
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
    ? located.estimated
      ? t('source.approxLine', { n: located.from })
      : located.from === located.to
        ? t('common.misc.line', { n: located.from })
        : t('common.misc.lines', { from: located.from, to: located.to })
    : '';

  return (
    <VStack gap={3}>
      {source && !compact && (
        <HStack gap={2} wrap="wrap" vAlign="center">
          <Badge label={source.doc_slug} variant="blue" />
          {source.run_id && <Badge label={`snapshot: ${source.run_id.slice(0, 8)}`} variant="neutral" />}
          {source.approximate && given && <Badge label={t('source.approxLine', { n: given })} variant="yellow" />}
        </HStack>
      )}

      {quote && !compact && (
        <Grid columns={{ minWidth: 220, max: 2 }} gap={3}>
          <Section variant="muted" padding={3}>
            <VStack gap={1}>
              <Text type="label" size="sm" color="secondary">
                {source.passage ? t('source.passageOfSource') : t('source.wikiSentence')}
              </Text>
              <Text size="sm">{quote}</Text>
            </VStack>
          </Section>
          <Section variant="muted" padding={3}>
            <VStack gap={1}>
              <Text type="label" size="sm" color="secondary">
                {located?.line
                  ? (located.estimated ? t('source.passageEstimated', { n: located.from }) : t('source.passageByKeyword', { lines }))
                  : t('source.passage')}
              </Text>
              {loading && <Spinner size="sm" />}
              {!loading && located?.line && <Text size="sm">{passage}</Text>}
              {!loading && !located?.line && !error && (
                <Text size="sm" color="secondary">
                  {/* No line to point at: the document is open all the same, and the reader finds the place. */}
                  {given === null
                    ? t('source.noLine')
                    : <>{t('source.notLocated')}
                        {search ? t('source.notLocatedKeyword', { keyword: search }) : t('source.notLocatedHint')}</>}
                </Text>
              )}
            </VStack>
          </Section>
        </Grid>
      )}

      {compact && !loading && !error && (
        <Section variant="muted" padding={3}>
          <VStack gap={1}>
            <Text size="sm" color="secondary">
              {lines || t('source.notPrecise')}
              {lines &&
                (source?.approximate
                  ? `${t('common.misc.pairSeparator')}${t('source.matchValue')}`
                  : source?.source_line && text.split('\n')[source.source_line - 1]?.includes(quote || '')
                    ? `${t('common.misc.pairSeparator')}${t('source.matchQuote')}`
                    : `${t('common.misc.pairSeparator')}${t('source.matchKeyword')}`)}
            </Text>
            {located?.line && <Text weight="semibold">{text.split('\n')[located.line - 1]}</Text>}
          </VStack>
        </Section>
      )}
      <HStack gap={2} vAlign="end" wrap="wrap">
        <StackItem size="fill">
          <TextInput
            label={t('source.searchLabel')}
            isLabelHidden
            placeholder={t('source.searchPlaceholder')}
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
              label={t('source.previous')}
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
              label={t('source.next')}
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
          {t('source.noFind', { keyword: search.trim() })}
        </Text>
      )}

      {loading && (
        <HStack hAlign="center" padding={6}>
          <Spinner label={t('source.loading')} />
        </HStack>
      )}
      {error && <Banner status="error" title={t('source.loadFailed')} description={error} />}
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
        <Text color="secondary">{t('source.empty')}</Text>
      )}
    </VStack>
  );
}
