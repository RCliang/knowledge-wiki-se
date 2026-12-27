import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AppShell } from '@astryxdesign/core/AppShell';
import { Divider } from '@astryxdesign/core/Divider';
import {
  SideNav,
  SideNavHeading,
  SideNavItem,
  SideNavSection,
} from '@astryxdesign/core/SideNav';
import { NavIcon } from '@astryxdesign/core/NavIcon';
import { Icon } from '@astryxdesign/core/Icon';
import { Badge } from '@astryxdesign/core/Badge';
import { Button } from '@astryxdesign/core/Button';
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl';
import { VStack } from '@astryxdesign/core/Stack';
import {
  BookOpenIcon,
  SparklesIcon,
  ExclamationTriangleIcon,
  CpuChipIcon,
  ClockIcon,
  Cog6ToothIcon,
  LanguageIcon,
} from '@heroicons/react/24/outline';
import { api, demoWiki, type SourceRef, type ProfileStatus } from './api';
import {
  DEFAULT_ROUTE,
  DEFAULT_WIKI_PATH,
  TABS,
  formatRoute,
  parseRoute,
  type DemoSample,
  type Route,
  type TabKey,
} from './route';
import { useI18n, type Locale } from './i18n';
import { SourceDrawer } from './components/SourceDrawer';
import { WikiPage } from './pages/WikiPage';
import { QueryPage } from './pages/QueryPage';
import { ConflictsPage } from './pages/ConflictsPage';
import { RunsPage } from './pages/RunsPage';
import { HistoryPage } from './pages/HistoryPage';
import { SettingsPage } from './pages/SettingsPage';
import { SetupPage } from './pages/SetupPage';
import { OverviewPage } from './pages/OverviewPage';

const UI_KEY = 'kwiki.ui';

interface LastView {
  tab?: unknown;
  wikiPath?: unknown;
}

function lastView(): LastView {
  try {
    return JSON.parse(localStorage.getItem(UI_KEY) ?? '{}') ?? {};
  } catch {
    return {}; // first visit, or storage the browser will not give out
  }
}

/** The language switch. Side by side where there is room; one button that changes over where the
 * navigation is folded down to its icons. The page stays where it is, with what was typed in it. */
function LanguageSwitch({ isFolded }: { isFolded: boolean }) {
  const { locale, setLocale, t } = useI18n();
  if (isFolded) {
    const other: Locale = locale === 'zh' ? 'en' : 'zh';
    return (
      <Button
        label={t('app.language.label')}
        aria-label={t('app.language.switchTo', { language: t(other === 'zh' ? 'app.language.zh' : 'app.language.en') })}
        isIconOnly
        variant="ghost"
        size="sm"
        icon={<Icon icon={LanguageIcon} size="sm" />}
        onClick={() => setLocale(other)}
      />
    );
  }
  return (
    <SegmentedControl
      value={locale}
      onChange={(value) => setLocale(value as Locale)}
      label={t('app.language.label')}
      size="sm"
      layout="fill"
    >
      <SegmentedControlItem value="zh" label={t('app.language.zh')} />
      <SegmentedControlItem value="en" label={t('app.language.en')} />
    </SegmentedControl>
  );
}

export default function App() {
  const { t, locale } = useI18n();
  const [saved] = useState(lastView);
  const [bareAddress] = useState(() => !parseRoute(window.location.hash));
  const [profile, setProfile] = useState<ProfileStatus | null>(null);
  const [setupRun, setSetupRun] = useState<string | null>(null);
  // Whether the navigation is folded down to its icons: the language switch goes by one button then.
  const [isFolded, setIsFolded] = useState(false);
  // Opening the app with no route in its address brings it back where it was left.
  const reopen: Route =
    TABS.includes(saved.tab as TabKey) && saved.tab !== 'wiki'
      ? { tab: saved.tab as TabKey }
      : { tab: 'wiki', param: typeof saved.wikiPath === 'string' && saved.wikiPath ? saved.wikiPath : DEFAULT_WIKI_PATH };
  // The address says where the app is. It is read when the page opens, and again on Back and Forward.
  const [route, setRoute] = useState<Route>(() => parseRoute(window.location.hash) ?? reopen);
  const tab = route.tab;
  // A page is mounted the first time it is opened and stays mounted after that: switching pages then
  // keeps its scroll position, what was typed, and anything still streaming into it. The others are
  // not built until they are opened.
  const [opened, setOpened] = useState<Set<TabKey>>(() => new Set<TabKey>([tab]));
  // What each page has selected stays with it while another page is open, so it keeps its place.
  const [wikiPath, setWikiPath] = useState(() => (route.tab === 'wiki' ? route.param : reopen.param) ?? DEFAULT_WIKI_PATH);
  const [runId, setRunId] = useState(() => (route.tab === 'runs' ? route.param : '') ?? '');
  const [sha, setSha] = useState(() => (route.tab === 'history' ? route.param : '') ?? '');
  const [activeSource, setActiveSource] = useState<SourceRef | null>(null);
  // Bumped when a build publishes or a rollback replaces the wiki, so pages drop what they cached.
  const [wikiVersion, setWikiVersion] = useState(0);

  useEffect(() => {
    setOpened((prev) => (prev.has(tab) ? prev : new Set(prev).add(tab)));
  }, [tab]);

  useEffect(() => {
    // The address shows where the app is from the start, so that it can be shared as it is.
    const url = formatRoute(route);
    if (window.location.hash !== url) history.replaceState(null, '', url);
    // Both come with Back and Forward, and hashchange with an address typed or pasted in.
    const onMove = () => setRoute(parseRoute(window.location.hash) ?? DEFAULT_ROUTE);
    window.addEventListener('popstate', onMove);
    window.addEventListener('hashchange', onMove);
    return () => {
      window.removeEventListener('popstate', onMove);
      window.removeEventListener('hashchange', onMove);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    // An address without a param, `#/wiki` on its own, leaves the page on whatever it was showing.
    if (tab === 'wiki' && route.param !== undefined) setWikiPath(route.param);
    else if (tab === 'runs' && route.param !== undefined) setRunId(route.param);
    else if (tab === 'history' && route.param !== undefined) setSha(route.param);
  }, [route, tab]);

  // Reopening the app with a bare address lands where it was left.
  useEffect(() => {
    try {
      localStorage.setItem(UI_KEY, JSON.stringify({ tab, wikiPath }));
    } catch {
      // storage unavailable: the next visit starts at the first page
    }
  }, [tab, wikiPath]);

  /** Moves to a route and makes it the address. `replace` leaves the browser's history as it is. */
  const go = useCallback((next: Route, replace = false) => {
    const url = formatRoute(next);
    if (window.location.hash !== url) history[replace ? 'replaceState' : 'pushState'](null, '', url);
    setRoute(next);
  }, []);
  // Opening a page of the sidebar names what it is showing, so that the address can be shared as it is.
  const selectTab = useCallback(
    (next: TabKey) =>
      go(
        next === 'wiki'
          ? { tab: next, param: wikiPath }
          : next === 'runs'
            ? { tab: next, ...(runId ? { param: runId } : {}) }
            : next === 'history'
              ? { tab: next, ...(sha ? { param: sha } : {}) }
              : { tab: next },
      ),
    [go, wikiPath, runId, sha],
  );
  const selectWikiPath = useCallback(
    (path: string, replace?: boolean) => go({ tab: 'wiki', param: path }, replace),
    [go],
  );
  const jumpToSlug = useCallback(
    (slug: string) => selectWikiPath(slug.includes('/') || slug.endsWith('.md') ? slug : `entities/${slug}.md`),
    [selectWikiPath],
  );
  const selectRun = useCallback(
    (id: string, replace?: boolean) => {
      // Asking for no run clears the choice, as for a run just discarded. The address without a param on
      // its own would leave the page on the run it was showing.
      if (!id) setRunId('');
      go({ tab: 'runs', ...(id ? { param: id } : {}) }, replace);
    },
    [go],
  );
  const selectSha = useCallback(
    (commit: string, replace?: boolean) => go({ tab: 'history', ...(commit ? { param: commit } : {}) }, replace),
    [go],
  );
  const wikiChanged = useCallback(() => setWikiVersion((version) => version + 1), []);
  // The ways from a page's rule summary into the conflicts page, by the routes it already has: the
  // record of one issue's decisions, and the pre-review check of a new document.
  const openIssue = useCallback((issueId: string) => go({ tab: 'conflicts', param: `all/live/${issueId}` }), [go]);
  const checkDocument = useCallback(() => go({ tab: 'conflicts', param: 'preview' }), [go]);
  const landed = useRef(false);
  useEffect(() => {
    let disposed = false;
    void api.profileStatus(locale).then((current) => {
      if (disposed) return;
      setProfile(current);
      // Where a bare address opens is decided once. The profile is read again when the language
      // changes, for the domain's name in that language, and that must not move the reader: the page
      // on show stays, with whatever was typed in it.
      if (landed.current || wikiVersion !== 0 || !bareAddress) return;
      landed.current = true;
      if (!current.built) go({ tab: 'setup' }, true);
      else if (!saved.tab && locale === 'en' && current.demo) go({ tab: 'demo' }, true); // the sample in the reader's language
      else if (current.active && !saved.tab) go({ tab: 'overview' }, true);
    }).catch(() => {});
    return () => { disposed = true; };
  }, [wikiVersion, bareAddress, go, saved.tab, locale]);


  useEffect(() => {
    if (!setupRun) return;
    let disposed = false;
    let timer: number | undefined;
    const poll = async () => {
      try {
        const detail = await api.getRunDetail(setupRun);
        if (disposed) return;
        if (detail.status === 'completed') {
          setSetupRun(null);
          wikiChanged();
          if (route.tab === 'runs' && route.param === setupRun) go({ tab: 'overview' });
          return;
        }
        if (['failed', 'cancelled', 'interrupted'].includes(detail.status)) {
          setSetupRun(null);
          return;
        }
      } catch { /* retry on transient errors */ }
      if (!disposed) timer = window.setTimeout(poll, 500);
    };
    void poll();
    return () => { disposed = true; window.clearTimeout(timer); };
  }, [setupRun, route.tab, route.param, go, wikiChanged]);

  // The sample the demo page shows: the one its address names, else the one written in the language
  // on show. Each sample is a library of its own, so nothing of one is shown as another's.
  const sample: DemoSample = route.sample ?? (locale === 'zh' ? 'engineering' : 'reading');
  // The service started on the built-in demo: its knowledge space page shows the sample of the language
  // on show, and opens a page of it where the sample is read, not in the wiki of the service. The
  // engineering sample is the knowledge base the service runs, so its conflicts are the conflicts
  // page's; another sample's are read where they are written, in that sample's own escalations page.
  const sampleOverviewProps = useMemo(
    () => (profile?.demo
      ? {
          library: demoWiki(sample),
          title: t(`wiki.demo.banner.title.${sample}`),
          onOpen: (path: string) => go({ tab: 'demo', sample, param: path }),
          onBrowse: () => go({ tab: 'demo', sample }),
          ...(sample === 'engineering' ? {} : {onConflicts: () => go({ tab: 'demo', sample, param: 'escalations.md' })}),
        }
      : {}),
    // The title is said again when the language changes; `t` itself is not listed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [profile?.demo, sample, go, locale],
  );

  return (
    <>
      <AppShell
        contentPadding={0}
        sideNav={
          <SideNav
            collapsible={{ defaultIsCollapsed: false, onCollapsedChange: setIsFolded }}
            resizable={{ defaultWidth: 256, minWidth: 210, maxWidth: 340 }}
            header={
              <SideNavHeading
                heading={t('app.brand')}
                subheading={profile?.active?.display?.title ?? profile?.active?.title ?? t('app.subheading')}
                icon={<NavIcon icon={<Icon icon={BookOpenIcon} size="sm" />} />}
              />
            }
            footer={
              <VStack gap={2}>
                <SideNavSection title={t('app.nav.sectionSystem')} isHeaderHidden>
                  <SideNavItem
                    label={t('app.nav.settings')}
                    icon={Cog6ToothIcon}
                    isSelected={tab === 'settings'}
                    onClick={() => selectTab('settings')}
                  />
                </SideNavSection>
                <LanguageSwitch isFolded={isFolded} />
              </VStack>
            }>
            <SideNavSection title={t('app.nav.sectionKnowledge')}>
              <SideNavItem label={t('app.nav.overview')} icon={BookOpenIcon} isSelected={tab === 'overview'} onClick={() => selectTab('overview')} />
              <SideNavItem label={t(profile?.built ? 'app.nav.structure' : 'app.nav.setup')} icon={SparklesIcon}
                isSelected={tab === 'setup'} onClick={() => selectTab('setup')} />
              <SideNavItem
                label={t('app.nav.wiki')}
                icon={BookOpenIcon}
                isSelected={tab === 'wiki'}
                onClick={() => selectTab('wiki')}
              />
              <SideNavItem
                label={t('app.nav.query')}
                icon={SparklesIcon}
                isSelected={tab === 'query'}
                endContent={<Badge label={t('common.misc.readOnly')} variant="yellow" />}
                onClick={() => selectTab('query')}
              />
              <SideNavItem
                label={t('app.nav.demo')}
                icon={BookOpenIcon}
                isSelected={tab === 'demo'}
                onClick={() => go({ tab: 'demo' })}
              />
              <SideNavItem
                label={t('app.nav.conflicts')}
                icon={ExclamationTriangleIcon}
                isSelected={tab === 'conflicts'}
                onClick={() => selectTab('conflicts')}
              />
            </SideNavSection>
            <Divider />
            <SideNavSection title={t('app.nav.sectionEvolution')}>
              <SideNavItem
                label={t('app.nav.runs')}
                icon={CpuChipIcon}
                isSelected={tab === 'runs'}
                onClick={() => selectTab('runs')}
              />
              <SideNavItem
                label={t('app.nav.history')}
                icon={ClockIcon}
                isSelected={tab === 'history'}
                onClick={() => selectTab('history')}
              />
            </SideNavSection>
          </SideNav>
        }>
        {tab === 'setup' && <SetupPage onOpenSettings={() => selectTab('settings')}
          onBrowse={() => profile?.built ? selectTab('wiki') : go({ tab: 'demo', param: DEFAULT_WIKI_PATH })} onOpenRun={(id) => { setSetupRun(id); selectRun(id); }} />}
        {tab === 'overview' && <OverviewPage version={wikiVersion} onOpen={selectWikiPath}
          onSetup={() => selectTab('setup')} onBrowse={() => selectTab('wiki')}
          onConflicts={() => selectTab('conflicts')}
          {...(profile?.demo ? sampleOverviewProps : {})} />}
        {tab === 'demo' && <WikiPage key={sample} library={demoWiki(sample)} isDemo sample={sample}
          selectedPath={route.param ?? DEFAULT_WIKI_PATH}
          onSelectPath={(path, replace) => go({ tab: 'demo', sample: route.sample, param: path }, replace)}
          onOpenSource={(source) => setActiveSource({ ...source, sample })}
          onGoToBuilds={() => selectTab('setup')}
          onOpenOtherSample={(other: DemoSample) => go({ tab: 'demo', sample: other })} wikiVersion={0} />}
        {opened.has('wiki') && (
          <WikiPage
            isHidden={tab !== 'wiki'}
            selectedPath={wikiPath}
            onSelectPath={selectWikiPath}
            onOpenSource={setActiveSource}
            onGoToBuilds={() => selectTab('runs')}
            wikiVersion={wikiVersion}
            onOpenIssue={openIssue}
            onCheckDocument={checkDocument}
          />
        )}
        {opened.has('query') && (
          <QueryPage isHidden={tab !== 'query'} onJumpToSlug={jumpToSlug} onJumpToPath={selectWikiPath}
            onOpenSource={setActiveSource} wikiVersion={wikiVersion} />
        )}
        {opened.has('conflicts') && (
          <ConflictsPage
            selection={tab === 'conflicts' ? route.param : undefined}
            select={(param) => go({tab: 'conflicts', param})}
            isHidden={tab !== 'conflicts'}
            onJumpToPath={selectWikiPath}
            onJumpToSlug={jumpToSlug}
            onOpenSource={setActiveSource}
            onDecided={wikiChanged}
          />
        )}
        {opened.has('runs') && (
          <RunsPage
            isHidden={tab !== 'runs'}
            selectedRunId={runId}
            onSelectRun={selectRun}
            onWikiChanged={wikiChanged}
            onOpenSource={setActiveSource}
          />
        )}
        {opened.has('history') && (
          <HistoryPage
            isHidden={tab !== 'history'}
            selectedSha={sha}
            onSelectSha={selectSha}
            onWikiChanged={wikiChanged}
          />
        )}
        {opened.has('settings') && <SettingsPage isHidden={tab !== 'settings'} />}
      </AppShell>

      <SourceDrawer source={activeSource} onClose={() => setActiveSource(null)} />
    </>
  );
}
