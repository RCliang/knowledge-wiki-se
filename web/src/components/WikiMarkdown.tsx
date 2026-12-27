import { createContext, Fragment, useContext, useEffect, isValidElement, useRef, type ReactNode } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { VStack, HStack } from '@astryxdesign/core/Stack';
import { Heading } from '@astryxdesign/core/Heading';
import { Text } from '@astryxdesign/core/Text';
import { Button } from '@astryxdesign/core/Button';
import { Banner } from '@astryxdesign/core/Banner';
import { CodeBlock } from '@astryxdesign/core/CodeBlock';
import { Divider } from '@astryxdesign/core/Divider';
import { Card } from '@astryxdesign/core/Card';
import type { SourceRef } from '../api';
import { isBlockOf } from '../search';
import { useI18n } from '../i18n';

const FRONTMATTER_RE = /^---[ \t]*\r?\n[\s\S]*?\r?\n---[ \t]*(?:\r?\n|$)/;
const INLINE_TOKEN_RE = /(\[\[[^\]|#]+(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]|\[source:\s*[^\]|]+(?:\|\s*as-of:\s*[^\]]+)?\])/g;

/** A line of the page's markdown, to be set off from the rest: where a search hit points. The issues
 * a hit found standing at that line, when any, open by default in the rule summary. */
export interface PageFocus {
  line: number;
  text: string;
  issueIds?: string[];
}

/** A line of the page's markdown where an issue stands, and the issues standing there. */
export interface RuleLine {
  line: number;
  issueIds: string[];
}

/** Whether the table row being drawn is the one a hit points at; its cells cannot tell on their own. */
const InHitRow = createContext(false);

function Marked({ isMarked, children }: { isMarked: boolean; children: ReactNode }) {
  // Set off until another page is opened, so the reader can see where the search led.
  return isMarked ? (
    <Card variant="yellow" padding={3} data-kwiki-hit="">
      {children}
    </Card>
  ) : (
    <>{children}</>
  );
}

function stripFrontmatter(md: string): string {
  return md.replace(FRONTMATTER_RE, '').trim();
}

function sentenceText(node: ReactNode): string {
  /** The text of a paragraph through its inline markup, so a citation carries the whole sentence. */
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(sentenceText).join('');
  if (isValidElement<{ children?: ReactNode }>(node)) return sentenceText(node.props.children);
  return '';
}

function renderInlineTokens(
  text: string,
  sources: SourceRef[],
  quote: string,
  pairSeparator: string,
  onSelectSlug?: (slug: string) => void,
  onSelectSource?: (source: SourceRef) => void,
): ReactNode[] {
  const bySlug = new Map(sources.map((s) => [s.doc_slug, s]));
  const parts = text.split(INLINE_TOKEN_RE);
  return parts.map((part, idx) => {
    if (part.startsWith('[[') && part.endsWith(']]')) {
      const inner = part.slice(2, -2);
      const [rawTarget, alias] = inner.split('|');
      const slug = rawTarget.split('#')[0].trim();
      const label = (alias || slug).trim();
      return (
        <Button
          key={`wl-${idx}`}
          label={`[[${label}]]`}
          variant="ghost"
          size="sm"
          onClick={() => onSelectSlug?.(slug)}
        />
      );
    }
    if (part.startsWith('[source:') && part.endsWith(']')) {
      const body = part.slice(8, -1).trim();
      const [rawSlug, rawAsOf] = body.split('|');
      const docSlug = rawSlug.trim();
      const asOf = rawAsOf ? rawAsOf.replace(/^as-of:/i, '').trim() : '';
      const matched =
        bySlug.get(docSlug) ||
        bySlug.get(docSlug.replace(/-part\d+$/, '')) || {
          doc_slug: docSlug,
          title: docSlug,
          url: null,
          revision_id: null,
          run_id: null,
        };
      const label = asOf ? `${matched.title || docSlug}${pairSeparator}${asOf}` : matched.title || docSlug;
      return (
        <Button
          key={`src-${idx}`}
          label={label}
          variant="secondary"
          size="sm"
          onClick={() => onSelectSource?.({ ...matched, quote })}
        />
      );
    }
    return <Fragment key={`txt-${idx}`}>{part}</Fragment>;
  });
}

function transformChildren(
  children: ReactNode,
  sources: SourceRef[],
  quote: string,
  pairSeparator: string,
  onSelectSlug?: (slug: string) => void,
  onSelectSource?: (source: SourceRef) => void,
): ReactNode {
  if (typeof children === 'string') {
    return renderInlineTokens(children, sources, quote, pairSeparator, onSelectSlug, onSelectSource);
  }
  if (Array.isArray(children)) {
    return children.map((child, i) => (
      <Fragment key={i}>
        {transformChildren(child, sources, quote, pairSeparator, onSelectSlug, onSelectSource)}
      </Fragment>
    ));
  }
  return children;
}

export function WikiMarkdown({
  markdown,
  sources = [],
  focus = null,
  onSelectSlug,
  onSelectSource,
  ruleLines = [],
  onLocateRule,
}: {
  markdown: string;
  sources?: SourceRef[];
  /** The line the reader was brought to this page for: its block is set off and scrolled into view. */
  focus?: PageFocus | null;
  onSelectSlug?: (slug: string) => void;
  onSelectSource?: (source: SourceRef) => void;
  /** Where the page's issues stand, by the line of the markdown: a conflict line that is one of
   * their places is marked as the original record and offers the way to its rule in the summary.
   * A line that cannot be found as drawn binds nothing — the summary stands at the page alone. */
  ruleLines?: RuleLine[];
  onLocateRule?: (issueId: string) => void;
}) {
  const { t } = useI18n();
  const pairSeparator = t('common.misc.pairSeparator');
  const conflictTitle = t('wiki.conflict.bannerTitle');
  const clean = stripFrontmatter(markdown);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const hit = (node: ReactNode) => focus !== null && isBlockOf(sentenceText(node), focus.text);
  const lines = markdown.split('\n');
  const recordLabel = t('wiki.rule.originalRecord');
  const rulesIn = (block: string): string[] => {
    if (!onLocateRule || !block.includes('CONFLICT:') || !ruleLines.length) return [];
    const found: string[] = [];
    for (const { line, issueIds } of ruleLines) {
      const text = lines[line - 1];
      if (text?.includes('CONFLICT:') && isBlockOf(block, text)) found.push(...issueIds);
    }
    return [...new Set(found)];
  };
  // A conflict line stays as it was written, said to be the record, with the way up to its rule.
  const conflict = (block: string, drawn: ReactNode) => {
    const ids = rulesIn(block);
    return (
      <VStack gap={1}>
        {ids.length > 0 && (
          <Text type="label" size="sm" color="secondary">
            {recordLabel}
          </Text>
        )}
        <Banner
          status="warning"
          title={conflictTitle}
          description={drawn}
          endContent={ids.length > 0 ? (
            <Button size="sm" variant="secondary" label={t('wiki.rule.toSummary')} onClick={() => onLocateRule?.(ids[0])} />
          ) : undefined}
        />
      </VStack>
    );
  };

  useEffect(() => {
    if (focus === null) return;
    rootRef.current?.querySelector('[data-kwiki-hit]')?.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }, [focus, markdown]);

  return (
    <VStack ref={rootRef} gap={3}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: ({ children }) => (
            <Marked isMarked={hit(children)}>
              <Heading level={1}>{children}</Heading>
            </Marked>
          ),
          h2: ({ children }) => (
            <VStack gap={1} paddingBlockStart={2}>
              <Marked isMarked={hit(children)}>
                <Heading level={2}>{children}</Heading>
              </Marked>
              <Divider />
            </VStack>
          ),
          h3: ({ children }) => (
            <Marked isMarked={hit(children)}>
              <Heading level={3}>{children}</Heading>
            </Marked>
          ),
          h4: ({ children }) => (
            <Marked isMarked={hit(children)}>
              <Heading level={4}>{children}</Heading>
            </Marked>
          ),
          p: ({ children }) => {
            const cite = (node: ReactNode) =>
              transformChildren(node, sources, sentenceText(node), pairSeparator, onSelectSlug, onSelectSource);
            return (
              <Marked isMarked={hit(children)}>
                {sentenceText(children).includes('CONFLICT:') ? (
                  conflict(sentenceText(children), cite(children))
                ) : (
                  <Text as="p" display="block">
                    {cite(children)}
                  </Text>
                )}
              </Marked>
            );
          },
          ul: ({ children }) => (
            <VStack as="ul" gap={1.5} paddingInlineStart={4}>
              {children}
            </VStack>
          ),
          ol: ({ children }) => (
            <VStack as="ol" gap={1.5} paddingInlineStart={4}>
              {children}
            </VStack>
          ),
          li: ({ children }) => {
            const cite = (node: ReactNode) =>
              transformChildren(node, sources, sentenceText(node), pairSeparator, onSelectSlug, onSelectSource);
            return (
              <Marked isMarked={hit(children)}>
                {sentenceText(children).includes('CONFLICT:') ? (
                  conflict(sentenceText(children), cite(children))
                ) : (
                  <Text as="p" display="block">
                    • {cite(children)}
                  </Text>
                )}
              </Marked>
            );
          },
          blockquote: ({ children }) => (
            <Card variant="muted" padding={3}>
              {children}
            </Card>
          ),
          hr: () => <Divider />,
          code: ({ className, children }) => {
            const codeText = String(children).replace(/\n$/, '');
            const langMatch = /language-(\w+)/.exec(className || '');
            if (langMatch || codeText.includes('\n')) {
              return (
                <CodeBlock
                  code={codeText}
                  language={langMatch ? langMatch[1] : 'plaintext'}
                  width="100%"
                  isWrapped
                />
              );
            }
            return <Text type="code">{codeText}</Text>;
          },
          pre: ({ children }) => <>{children}</>,
          table: ({ children }) => (
            <Card variant="default" padding={2}>
              <VStack isScrollable>
                <table>{children}</table>
              </VStack>
            </Card>
          ),
          tr: ({ children }) => <InHitRow.Provider value={hit(children)}><tr>{children}</tr></InHitRow.Provider>,
          th: ({ children }) => {
            const inHitRow = useContext(InHitRow);
            const cell = (
              <HStack padding={1.5}>
                <Text weight="semibold" size="sm">
                  {children}
                </Text>
              </HStack>
            );
            return <th>{inHitRow ? <Marked isMarked>{cell}</Marked> : cell}</th>;
          },
          td: ({ children }) => {
            const inHitRow = useContext(InHitRow);
            const cell = (
              <HStack padding={1.5}>
                  <Text size="sm">
                    {transformChildren(children, sources, sentenceText(children), pairSeparator, onSelectSlug, onSelectSource)}
                  </Text>
              </HStack>
            );
            return <td>{inHitRow ? <Marked isMarked>{cell}</Marked> : cell}</td>;
          },
        }}>
        {clean}
      </ReactMarkdown>
    </VStack>
  );
}
