import { Fragment, type ReactNode } from 'react';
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

const FRONTMATTER_RE = /^---[ \t]*\r?\n[\s\S]*?\r?\n---[ \t]*(?:\r?\n|$)/;
const INLINE_TOKEN_RE = /(\[\[[^\]|#]+(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]|\[source:\s*[^\]|]+(?:\|\s*as-of:\s*[^\]]+)?\])/g;

function stripFrontmatter(md: string): string {
  return md.replace(FRONTMATTER_RE, '').trim();
}

function renderInlineTokens(
  text: string,
  sources: SourceRef[],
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
      const label = asOf ? `${matched.title || docSlug} · ${asOf}` : matched.title || docSlug;
      return (
        <Button
          key={`src-${idx}`}
          label={label}
          variant="secondary"
          size="sm"
          onClick={() => onSelectSource?.(matched)}
        />
      );
    }
    return <Fragment key={`txt-${idx}`}>{part}</Fragment>;
  });
}

function transformChildren(
  children: ReactNode,
  sources: SourceRef[],
  onSelectSlug?: (slug: string) => void,
  onSelectSource?: (source: SourceRef) => void,
): ReactNode {
  if (typeof children === 'string') {
    return renderInlineTokens(children, sources, onSelectSlug, onSelectSource);
  }
  if (Array.isArray(children)) {
    return children.map((child, i) => (
      <Fragment key={i}>{transformChildren(child, sources, onSelectSlug, onSelectSource)}</Fragment>
    ));
  }
  return children;
}

function extractPlainText(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(extractPlainText).join('');
  return '';
}

export function WikiMarkdown({
  markdown,
  sources = [],
  onSelectSlug,
  onSelectSource,
}: {
  markdown: string;
  sources?: SourceRef[];
  onSelectSlug?: (slug: string) => void;
  onSelectSource?: (source: SourceRef) => void;
}) {
  const clean = stripFrontmatter(markdown);

  return (
    <VStack gap={3}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: ({ children }) => <Heading level={1}>{children}</Heading>,
          h2: ({ children }) => (
            <VStack gap={1} paddingBlockStart={2}>
              <Heading level={2}>{children}</Heading>
              <Divider />
            </VStack>
          ),
          h3: ({ children }) => <Heading level={3}>{children}</Heading>,
          h4: ({ children }) => <Heading level={4}>{children}</Heading>,
          p: ({ children }) => {
            const plain = extractPlainText(children);
            if (plain.includes('CONFLICT:')) {
              return (
                <Banner
                  status="warning"
                  title="跨文档口径冲突（CONFLICT）"
                  description={transformChildren(children, sources, onSelectSlug, onSelectSource)}
                />
              );
            }
            return (
              <Text as="p" display="block">
                {transformChildren(children, sources, onSelectSlug, onSelectSource)}
              </Text>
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
            const plain = extractPlainText(children);
            if (plain.includes('CONFLICT:')) {
              return (
                <Banner
                  status="warning"
                  title="跨文档口径冲突（CONFLICT）"
                  description={transformChildren(children, sources, onSelectSlug, onSelectSource)}
                />
              );
            }
            return (
              <Text as="p" display="block">
                • {transformChildren(children, sources, onSelectSlug, onSelectSource)}
              </Text>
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
          tr: ({ children }) => <tr>{children}</tr>,
          th: ({ children }) => (
            <th>
              <HStack padding={1.5}>
                <Text weight="semibold" size="sm">
                  {children}
                </Text>
              </HStack>
            </th>
          ),
          td: ({ children }) => (
            <td>
              <HStack padding={1.5}>
                <Text size="sm">{transformChildren(children, sources, onSelectSlug, onSelectSource)}</Text>
              </HStack>
            </td>
          ),
        }}>
        {clean}
      </ReactMarkdown>
    </VStack>
  );
}
