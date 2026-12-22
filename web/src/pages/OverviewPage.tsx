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
import { api, type ProfileStatus, type SpaceOverview, type WikiLibrary } from '../api';
import { useI18n } from '../i18n';

export function OverviewPage({ version, onOpen, onSetup, onBrowse, onConflicts, library, title }: {
  version: number;
  /** The wiki this page is the knowledge space of: the service's own, else a pre-built sample's. */
  library?: WikiLibrary;
  /** What the knowledge space is called when it is not the configured domain, as for a sample. */
  title?: string;
  onOpen: (path: string) => void;
  onSetup: () => void;
  onBrowse: () => void;
  onConflicts: () => void;
}) {
  const { t, locale, format, describeError } = useI18n();
  const [data, setData] = useState<SpaceOverview | null>(null);
  const [profile, setProfile] = useState<ProfileStatus | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let disposed = false;
    Promise.all([(library ?? api).overview(), api.profileStatus(locale)])
      .then(([overview, current]) => {
        if (!disposed) { setData(overview); setProfile(current); setError(''); }
      }).catch((reason: unknown) => { if (!disposed) setError(describeError(reason)); });
    return () => { disposed = true; };
  }, [version, locale, describeError, library]);
  // Type names in the language on show: what the service translated, else what was saved.
  const names = data?.type_names ?? profile?.active?.display?.entity_types ?? profile?.active?.entity_types
    ?? profile?.configured?.display?.entity_types ?? profile?.configured?.entity_types ?? {};
  return (
    <Layout height="fill" header={<LayoutHeader padding={3} hasDivider>
      <HStack hAlign="between" vAlign="center">
        <Heading level={2}>{t('app.nav.overview')}</Heading>
        <Button label={t('app.nav.structure')} variant="secondary" onClick={onSetup} />
      </HStack>
    </LayoutHeader>} content={<LayoutContent padding={5}>
      <VStack maxWidth={1080} gap={5}>
        {error && <Banner status="error" title={t('common.state.loadFailed')} description={error} />}
        {data && <>
          <VStack gap={1}>
            <Heading level={1}>{title ?? profile?.active?.display?.title ?? profile?.active?.title
              ?? profile?.configured?.display?.title ?? profile?.configured?.title ?? t('overview.untitled')}</Heading>
            <Text color="secondary">{t('overview.hint')}</Text>
          </VStack>
          {data.entity_count === 0 ? <VStack gap={3}>
            <Banner status="info" title={t('overview.notBuilt')} />
            <HStack><Button label={t('app.nav.setup')} onClick={onSetup} /></HStack> {/* off the banner's ground */}
          </VStack> :
            <>
              <Grid columns={{ minWidth: 220, max: 3 }} gap={3}>
                {([
                  [t('overview.cards.entities'), data.entity_count],
                  [t('overview.cards.types'), data.groups.length],
                  [t('overview.cards.conflicts'), data.conflict_mentions],
                ] as [string, number][]).map(([label, value]) =>
                  <Card key={label} padding={4}><VStack gap={1}>
                    <Text color="secondary" size="sm">{label}</Text><Heading level={2}>{format.number(value)}</Heading>
                  </VStack></Card>)}
              </Grid>
              <HStack hAlign="between" vAlign="center">
                <Heading level={3}>{t('overview.recommended')}</Heading>
                <Button label={t('overview.browseAll')} variant="ghost" onClick={onBrowse} />
              </HStack>
              <VStack gap={3}>
                {data.entries.map((page) => <VStack key={page.path} gap={1}>
                  <HStack hAlign="between" vAlign="center">
                    <Heading level={4}>{page.aliases[0] ?? page.name}</Heading>
                    <Button label={t('common.action.open')} variant="ghost" onClick={() => onOpen(page.path)} />
                  </HStack>
                  <Text color="secondary">{page.description}</Text><Divider />
                </VStack>)}
              </VStack>
              <Heading level={3}>{t('overview.types')}</Heading>
              {data.groups.map((group) => <HStack key={group.type} hAlign="between">
                <Text>{names[group.type] || group.type}</Text><Text color="secondary">{format.number(group.count)}</Text>
              </HStack>)}
              {data.latest_change && <VStack gap={1}>
                <Heading level={3}>{t('overview.latestChange')}</Heading>
                <Text>{data.latest_change.subject}</Text>
                <Text size="sm" color="secondary">{format.dateTime(data.latest_change.date)}{t('common.misc.pairSeparator')}{data.latest_change.sha.slice(0, 8)}</Text>
              </VStack>}
              <Heading level={3}>{t('overview.pendingReview')}</Heading>
              <Button label={t('overview.viewConflicts', { n: format.number(data.conflict_mentions) })} variant="secondary" onClick={onConflicts} />
              {data.open_questions.map((path) => <Button key={path} label={path.split('/').pop() || path}
                variant="ghost" onClick={() => onOpen(path)} />)}
            </>}
        </>}
      </VStack>
    </LayoutContent>} />
  );
}
