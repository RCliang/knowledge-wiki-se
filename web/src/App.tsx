import { useCallback, useEffect, useState } from 'react';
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
import {
  BookOpenIcon,
  SparklesIcon,
  ExclamationTriangleIcon,
  CpuChipIcon,
  ClockIcon,
  Cog6ToothIcon,
} from '@heroicons/react/24/outline';
import { api, demoWiki, type SourceRef, type ProfileStatus } from './api';
import {
  DEFAULT_ROUTE,
  DEFAULT_WIKI_PATH,
  TABS,
  formatRoute,
  parseRoute,
  type Route,
  type TabKey,
} from './route';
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

export default function App() {
  const [saved] = useState(lastView);
  const [bareAddress] = useState(() => !parseRoute(window.location.hash));
  const [profile, setProfile] = useState<ProfileStatus | null>(null);
  const [setupRun, setSetupRun] = useState<string | null>(null);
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
  useEffect(() => {
    let disposed = false;
    void api.profileStatus().then((current) => {
      if (disposed) return;
      setProfile(current);
      if (wikiVersion === 0 && bareAddress && !current.built) go({ tab: 'setup' }, true);
      else if (wikiVersion === 0 && bareAddress && current.active && !saved.tab) go({ tab: 'overview' }, true);
    }).catch(() => {});
    return () => { disposed = true; };
  }, [wikiVersion, bareAddress, go, saved.tab]);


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

  return (
    <>
      <AppShell
        contentPadding={0}
        sideNav={
          <SideNav
            collapsible
            resizable={{ defaultWidth: 256, minWidth: 210, maxWidth: 340 }}
            header={
              <SideNavHeading
                heading="knowledge-wiki"
                subheading={profile?.active?.title ?? '自托管知识库'}
                icon={<NavIcon icon={<Icon icon={BookOpenIcon} size="sm" />} />}
              />
            }
            footer={
              <SideNavSection title="系统设置" isHeaderHidden>
                <SideNavItem
                  label="配置与 Prompt"
                  icon={Cog6ToothIcon}
                  isSelected={tab === 'settings'}
                  onClick={() => selectTab('settings')}
                />
              </SideNavSection>
            }>
            <SideNavSection title="知识工作台">
              <SideNavItem label="知识空间" icon={BookOpenIcon} isSelected={tab === 'overview'} onClick={() => selectTab('overview')} />
              <SideNavItem label={profile?.built ? "领域与结构" : "创建知识库"} icon={SparklesIcon}
                isSelected={tab === 'setup'} onClick={() => selectTab('setup')} />
              <SideNavItem
                label="知识库与图谱"
                icon={BookOpenIcon}
                isSelected={tab === 'wiki'}
                onClick={() => selectTab('wiki')}
              />
              <SideNavItem
                label="溯源问答"
                icon={SparklesIcon}
                isSelected={tab === 'query'}
                endContent={<Badge label="只读" variant="yellow" />}
                onClick={() => selectTab('query')}
              />
              <SideNavItem
                label="冲突与风险"
                icon={ExclamationTriangleIcon}
                isSelected={tab === 'conflicts'}
                onClick={() => selectTab('conflicts')}
              />
            </SideNavSection>
            <Divider />
            <SideNavSection title="同步与演进">
              <SideNavItem
                label="语料与构建"
                icon={CpuChipIcon}
                isSelected={tab === 'runs'}
                onClick={() => selectTab('runs')}
              />
              <SideNavItem
                label="版本历史与 Diff"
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
          onConflicts={() => selectTab('conflicts')} />}
        {tab === 'demo' && <WikiPage library={demoWiki} isDemo selectedPath={route.param ?? DEFAULT_WIKI_PATH}
          onSelectPath={(path, replace) => go({ tab: 'demo', param: path }, replace)}
          onOpenSource={(source) => setActiveSource({ ...source, demo: true })}
          onGoToBuilds={() => selectTab('setup')} wikiVersion={0} />}
        {opened.has('wiki') && (
          <WikiPage
            isHidden={tab !== 'wiki'}
            selectedPath={wikiPath}
            onSelectPath={selectWikiPath}
            onOpenSource={setActiveSource}
            onGoToBuilds={() => selectTab('runs')}
            wikiVersion={wikiVersion}
          />
        )}
        {opened.has('query') && (
          <QueryPage isHidden={tab !== 'query'} onJumpToSlug={jumpToSlug} onOpenSource={setActiveSource} />
        )}
        {opened.has('conflicts') && (
          <ConflictsPage
            selection={tab === 'conflicts' ? route.param : undefined}
            select={(param) => go({tab: 'conflicts', param})}
            isHidden={tab !== 'conflicts'}
            onJumpToPath={selectWikiPath}
            onJumpToSlug={jumpToSlug}
            onOpenSource={setActiveSource}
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
