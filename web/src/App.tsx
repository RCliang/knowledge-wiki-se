import { useState } from 'react';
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
import type { SourceRef } from './api';
import { SourceDrawer } from './components/SourceDrawer';
import { WikiPage } from './pages/WikiPage';
import { QueryPage } from './pages/QueryPage';
import { ConflictsPage } from './pages/ConflictsPage';
import { RunsPage } from './pages/RunsPage';
import { HistoryPage } from './pages/HistoryPage';
import { SettingsPage } from './pages/SettingsPage';

type TabKey = 'wiki' | 'query' | 'conflicts' | 'runs' | 'history' | 'settings';

export default function App() {
  const [tab, setTab] = useState<TabKey>('wiki');
  const [selectedWikiPath, setSelectedWikiPath] = useState<string>('_index.md');
  const [activeSource, setActiveSource] = useState<SourceRef | null>(null);

  const jumpToSlug = (slug: string) => {
    const path = slug.includes('/') || slug.endsWith('.md') ? slug : `entities/${slug}.md`;
    setSelectedWikiPath(path);
    setTab('wiki');
  };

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
                subheading="自部署研发知识库 · Butter"
                icon={<NavIcon icon={<Icon icon={BookOpenIcon} size="sm" />} />}
              />
            }
            footer={
              <SideNavSection title="系统设置" isHeaderHidden>
                <SideNavItem
                  label="配置与 Prompt"
                  icon={Cog6ToothIcon}
                  isSelected={tab === 'settings'}
                  onClick={() => setTab('settings')}
                />
              </SideNavSection>
            }>
            <SideNavSection title="知识工作台">
              <SideNavItem
                label="知识库与图谱"
                icon={BookOpenIcon}
                isSelected={tab === 'wiki'}
                onClick={() => setTab('wiki')}
              />
              <SideNavItem
                label="溯源问答"
                icon={SparklesIcon}
                isSelected={tab === 'query'}
                endContent={<Badge label="只读" variant="yellow" />}
                onClick={() => setTab('query')}
              />
              <SideNavItem
                label="冲突与风险"
                icon={ExclamationTriangleIcon}
                isSelected={tab === 'conflicts'}
                onClick={() => setTab('conflicts')}
              />
            </SideNavSection>
            <Divider />
            <SideNavSection title="同步与演进">
              <SideNavItem
                label="飞书同步与构建"
                icon={CpuChipIcon}
                isSelected={tab === 'runs'}
                onClick={() => setTab('runs')}
              />
              <SideNavItem
                label="版本历史与 Diff"
                icon={ClockIcon}
                isSelected={tab === 'history'}
                onClick={() => setTab('history')}
              />
            </SideNavSection>
          </SideNav>
        }>
        {tab === 'wiki' && (
          <WikiPage
            selectedPath={selectedWikiPath}
            onSelectPath={setSelectedWikiPath}
            onOpenSource={setActiveSource}
          />
        )}
        {tab === 'query' && (
          <QueryPage onJumpToSlug={jumpToSlug} onOpenSource={setActiveSource} />
        )}
        {tab === 'conflicts' && (
          <ConflictsPage
            onJumpToPath={(path) => {
              setSelectedWikiPath(path);
              setTab('wiki');
            }}
            onJumpToSlug={jumpToSlug}
            onOpenSource={setActiveSource}
          />
        )}
        {tab === 'runs' && <RunsPage onOpenSource={setActiveSource} />}
        {tab === 'history' && <HistoryPage />}
        {tab === 'settings' && <SettingsPage />}
      </AppShell>

      <SourceDrawer source={activeSource} onClose={() => setActiveSource(null)} />
    </>
  );
}
