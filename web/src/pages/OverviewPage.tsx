import { useEffect, useState } from 'react';
import { Layout, LayoutContent, LayoutHeader } from '@astryxdesign/core/Layout';
import { HStack, VStack } from '@astryxdesign/core/Stack';
import { Heading } from '@astryxdesign/core/Heading';
import { Text } from '@astryxdesign/core/Text';
import { Grid } from '@astryxdesign/core/Grid';
import { Card } from '@astryxdesign/core/Card';
import { Button } from '@astryxdesign/core/Button';
import { Banner } from '@astryxdesign/core/Banner';
import { Divider } from '@astryxdesign/core/Divider';
import { api, type SpaceOverview, type ProfileStatus } from '../api';

export function OverviewPage({ version, onOpen, onSetup, onBrowse, onConflicts }: {
  version: number;
  onOpen: (path: string) => void;
  onSetup: () => void;
  onBrowse: () => void;
  onConflicts: () => void;
}) {
  const [data, setData] = useState<SpaceOverview | null>(null);
  const [profile, setProfile] = useState<ProfileStatus | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let disposed = false;
    Promise.all([api.overview(), api.profileStatus()])
      .then(([overview, current]) => {
        if (!disposed) { setData(overview); setProfile(current); setError(''); }
      }).catch((reason: unknown) => { if (!disposed) setError(String(reason)); });
    return () => { disposed = true; };
  }, [version]);
  const names = profile?.active?.entity_types ?? profile?.configured?.entity_types ?? {};
  return (
    <Layout height="fill" header={<LayoutHeader padding={3} hasDivider>
      <HStack hAlign="between" vAlign="center">
        <Heading level={2}>知识空间</Heading>
        <Button label="领域与结构" variant="secondary" onClick={onSetup} />
      </HStack>
    </LayoutHeader>} content={<LayoutContent padding={5}>
      <VStack maxWidth={1080} gap={5}>
        {error && <Banner status="error" title="加载失败" description={error} />}
        {data && <>
          <VStack gap={1}>
            <Heading level={1}>{profile?.active?.title ?? profile?.configured?.title ?? '知识库'}</Heading>
            <Text color="secondary">从主题入口阅读已发布知识，或浏览完整目录。</Text>
          </VStack>
          {data.entity_count === 0 ? <Banner status="info" title="尚未生成知识库"
            endContent={<Button label="创建知识库" onClick={onSetup} />} /> :
            <>
              <Grid columns={{ minWidth: 220, max: 3 }} gap={3}>
                {[['知识实体', data.entity_count], ['知识类型', data.groups.length], ['冲突提及', data.conflict_mentions]].map(([label, value]) =>
                  <Card key={label} padding={4}><VStack gap={1}>
                    <Text color="secondary" size="sm">{label}</Text><Heading level={2}>{value}</Heading>
                  </VStack></Card>)}
              </Grid>
              <HStack hAlign="between" vAlign="center">
                <Heading level={3}>推荐阅读</Heading>
                <Button label="完整目录" variant="ghost" onClick={onBrowse} />
              </HStack>
              <VStack gap={3}>
                {data.entries.map((page) => <VStack key={page.path} gap={1}>
                  <HStack hAlign="between" vAlign="center">
                    <Heading level={4}>{page.aliases[0] ?? page.name}</Heading>
                    <Button label="打开" variant="ghost" onClick={() => onOpen(page.path)} />
                  </HStack>
                  <Text color="secondary">{page.description}</Text><Divider />
                </VStack>)}
              </VStack>
              <Heading level={3}>知识类型</Heading>
              {data.groups.map((group) => <HStack key={group.type} hAlign="between">
                <Text>{names[group.type] || group.type}</Text><Text color="secondary">{group.count}</Text>
              </HStack>)}
              {data.latest_change && <VStack gap={1}>
                <Heading level={3}>最近发布</Heading>
                <Text>{data.latest_change.subject}</Text>
                <Text size="sm" color="secondary">{new Date(data.latest_change.date).toLocaleString()} · {data.latest_change.sha.slice(0, 8)}</Text>
              </VStack>}
              <Heading level={3}>待核验事项</Heading>
              <Button label={`查看 ${data.conflict_mentions} 处冲突提及`} variant="secondary" onClick={onConflicts} />
              {data.open_questions.map((path) => <Button key={path} label={path.split('/').pop() || path}
                variant="ghost" onClick={() => onOpen(path)} />)}
            </>}
        </>}
      </VStack>
    </LayoutContent>} />
  );
}
