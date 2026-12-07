import { useEffect, useState } from 'react';
import { Drawer, DrawerHeader } from '@astryxdesign/core/Drawer';
import { Layout, LayoutContent } from '@astryxdesign/core/Layout';
import { VStack, HStack } from '@astryxdesign/core/Stack';
import { CodeBlock } from '@astryxdesign/core/CodeBlock';
import { Banner } from '@astryxdesign/core/Banner';
import { Button } from '@astryxdesign/core/Button';
import { Badge } from '@astryxdesign/core/Badge';
import { Spinner } from '@astryxdesign/core/Spinner';
import { Text } from '@astryxdesign/core/Text';
import { Icon } from '@astryxdesign/core/Icon';
import { ArrowTopRightOnSquareIcon } from '@heroicons/react/24/outline';
import { api, type SourceRef } from '../api';

export function SourceDrawer({
  source,
  onClose,
}: {
  source: SourceRef | null;
  onClose: () => void;
}) {
  const [text, setText] = useState<string>('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!source) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setText('');
    api
      .getSourceDoc(source.doc_slug, source.run_id)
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

  return (
    <Drawer
      isOpen={source !== null}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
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
            <VStack gap={3}>
              {source && (
                <HStack gap={2} wrap="wrap" vAlign="center">
                  <Badge label={source.doc_slug} variant="blue" />
                  {source.run_id && <Badge label={`snapshot: ${source.run_id.slice(0, 8)}`} variant="neutral" />}
                </HStack>
              )}
              {loading && (
                <HStack hAlign="center" padding={6}>
                  <Spinner label="正在加载原始文档..." />
                </HStack>
              )}
              {error && <Banner status="error" title="无法加载原始文档" description={error} />}
              {!loading && !error && text && (
                <CodeBlock
                  code={text}
                  language="markdown"
                  title={`${source?.doc_slug}.txt`}
                  hasLineNumbers
                  isWrapped
                  width="100%"
                  maxHeight="75vh"
                />
              )}
              {!loading && !error && !text && (
                <Text color="secondary">文档内容为空。</Text>
              )}
            </VStack>
          </LayoutContent>
        }
      />
    </Drawer>
  );
}
