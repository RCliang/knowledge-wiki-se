import { useCallback, useEffect, useState } from 'react';
import { Layout, LayoutHeader, LayoutContent, LayoutPanel } from '@astryxdesign/core/Layout';
import { VStack, HStack } from '@astryxdesign/core/Stack';
import { Heading } from '@astryxdesign/core/Heading';
import { Text } from '@astryxdesign/core/Text';
import { Button } from '@astryxdesign/core/Button';
import { Badge } from '@astryxdesign/core/Badge';
import { Banner } from '@astryxdesign/core/Banner';
import { TextArea } from '@astryxdesign/core/TextArea';
import { Spinner } from '@astryxdesign/core/Spinner';
import { useToast } from '@astryxdesign/core/Toast';
import { api, type PromptDetail } from '../api';
import { useI18n } from '../i18n';
import { IntegrationsPanel } from '../components/IntegrationsPanel';

export function SettingsPage({ isHidden = false }: { isHidden?: boolean }) {
  const showToast = useToast();
  const { t, describeError } = useI18n();
  const [activeTab, setActiveTab] = useState<'config' | 'prompts' | 'integrations'>('config');

  // Config state
  const [configYaml, setConfigYaml] = useState('');
  const [loadingConfig, setLoadingConfig] = useState(true);
  const [savingConfig, setSavingConfig] = useState(false);

  // Prompt state
  const [promptNames, setPromptNames] = useState<string[]>([]);
  const [selectedPrompt, setSelectedPrompt] = useState<string>('');
  const [promptDetail, setPromptDetail] = useState<PromptDetail | null>(null);
  const [promptDraft, setPromptDraft] = useState('');
  const [savingPrompt, setSavingPrompt] = useState(false);

  const [error, setError] = useState<string | null>(null);

  const loadConfigData = useCallback(async () => {
    setLoadingConfig(true);
    setError(null);
    try {
      const { text } = await api.getConfig();
      setConfigYaml(text);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoadingConfig(false);
    }
  }, [describeError]);

  const loadPromptsList = useCallback(async () => {
    try {
      const list = await api.listPrompts();
      setPromptNames(list);
      if (list.length > 0 && !selectedPrompt) {
        setSelectedPrompt(list[0]);
      }
    } catch (err) {
      setError(describeError(err));
    }
  }, [selectedPrompt, describeError]);

  useEffect(() => {
    loadConfigData();
    loadPromptsList();
  }, [loadConfigData, loadPromptsList]);

  useEffect(() => {
    if (!selectedPrompt) return;
    let cancelled = false;
    api
      .getPrompt(selectedPrompt)
      .then((res) => {
        if (!cancelled) {
          setPromptDetail(res);
          setPromptDraft(res.content);
        }
      })
      .catch((err: Error) => {
        if (!cancelled) setError(describeError(err));
      });
    return () => {
      cancelled = true;
    };
  }, [selectedPrompt, describeError]);

  // The file goes back as it is edited, so that comments and layout stay; the service checks it
  // before writing anything.
  const handleSaveConfig = async () => {
    setSavingConfig(true);
    setError(null);
    try {
      const saved = await api.saveConfig(configYaml);
      setConfigYaml(saved.text);
      showToast({ body: t('settings.config.savedToast') });
    } catch (err) {
      setError(describeError(err));
    } finally {
      setSavingConfig(false);
    }
  };

  const handleLoadConfigExample = async () => {
    setError(null);
    try {
      const { text } = await api.getConfigExample();
      setConfigYaml(text);
      showToast({ body: t('settings.config.exampleLoaded') });
    } catch (err) {
      setError(describeError(err));
    }
  };

  const handleSavePrompt = async () => {
    if (!selectedPrompt) return;
    setSavingPrompt(true);
    setError(null);
    try {
      const saved = await api.savePrompt(selectedPrompt, promptDraft);
      setPromptDetail(saved);
      setPromptDraft(saved.content);
      showToast({ body: t('settings.prompts.savedToast', { name: selectedPrompt }) });
    } catch (err) {
      setError(describeError(err));
    } finally {
      setSavingPrompt(false);
    }
  };

  return (
    <Layout
      hidden={isHidden}
      height="fill"
      defaultHasDividers
      header={
        <LayoutHeader padding={3} hasDivider>
          <HStack hAlign="between" vAlign="center" wrap="wrap" gap={2}>
            <HStack gap={2} vAlign="center" wrap="wrap">
              <Heading level={2}>{t('settings.header.title')}</Heading>
              <HStack gap={1} wrap="wrap">
                <Button
                  label={t('settings.header.tabConfig')}
                  size="sm"
                  variant={activeTab === 'config' ? 'primary' : 'secondary'}
                  onClick={() => setActiveTab('config')}
                />
                <Button
                  label={t('settings.header.tabPrompts')}
                  size="sm"
                  variant={activeTab === 'prompts' ? 'primary' : 'secondary'}
                  onClick={() => setActiveTab('prompts')}
                />
                <Button
                  label={t('settings.header.tabIntegrations')}
                  size="sm"
                  variant={activeTab === 'integrations' ? 'primary' : 'secondary'}
                  onClick={() => setActiveTab('integrations')}
                />
              </HStack>
            </HStack>
            {activeTab === 'config' ? (
              <Button
                label={t('settings.header.saveConfig')}
                variant="primary"
                size="sm"
                isLoading={savingConfig}
                onClick={handleSaveConfig}
              />
            ) : activeTab === 'prompts' ? (
              <HStack gap={2} wrap="wrap">
                {promptDetail && (
                  <Button
                    label={t('settings.prompts.restoreBuiltin')}
                    variant="secondary"
                    size="sm"
                    onClick={() => setPromptDraft(promptDetail.builtin)}
                  />
                )}
                <Button
                  label={t('settings.prompts.saveOverride')}
                  variant="primary"
                  size="sm"
                  isLoading={savingPrompt}
                  onClick={handleSavePrompt}
                />
              </HStack>
            ) : null}
          </HStack>
        </LayoutHeader>
      }
      start={
        activeTab === 'prompts' ? (
          <LayoutPanel width={260} hasDivider padding={3} label={t('settings.prompts.listLabel')}>
            <VStack gap={1}>
              {promptNames.map((name) => (
                <Button
                  key={name}
                  label={`${name}.md`}
                  variant={selectedPrompt === name ? 'primary' : 'ghost'}
                  size="sm"
                  width="100%"
                  onClick={() => setSelectedPrompt(name)}
                />
              ))}
            </VStack>
          </LayoutPanel>
        ) : undefined
      }
      content={
        <LayoutContent padding={5}>
          <VStack gap={4} maxWidth={960}>
            {error && <Banner status="error" title={t('settings.state.saveOrLoadFailed')} description={error} isDismissable onDismiss={() => setError(null)} />}

            {activeTab === 'config' && (
              <VStack gap={3}>
                <HStack hAlign="end">
                  <Button
                    label={t('settings.config.loadExample')}
                    variant="secondary"
                    size="sm"
                    onClick={handleLoadConfigExample}
                  />
                </HStack>
                <Banner
                  status="info"
                  title={t('settings.config.infoTitle')}
                  description={t('settings.config.infoBody')}
                />
                {loadingConfig ? (
                  <HStack hAlign="center" padding={6}>
                    <Spinner label={t('settings.config.loading')} />
                  </HStack>
                ) : (
                  <TextArea
                    label={t('settings.config.editorLabel')}
                    value={configYaml}
                    onChange={setConfigYaml}
                    rows={26}
                    hasSpellCheck={false}
                  />
                )}
              </VStack>
            )}

            {activeTab === 'integrations' && <IntegrationsPanel />}

            {activeTab === 'prompts' && promptDetail && (
              <VStack gap={3}>
                <HStack gap={2} vAlign="center">
                  <Heading level={3}>{promptDetail.name}.md</Heading>
                  <Badge
                    label={promptDetail.overridden ? t('settings.prompts.overridden') : t('settings.prompts.builtin')}
                    variant={promptDetail.overridden ? 'yellow' : 'neutral'}
                  />
                </HStack>
                <Text size="sm" color="secondary">
                  {t('settings.prompts.hint')}
                </Text>
                {promptDetail.pending && <Banner status="warning" title={t('settings.prompts.pendingTitle')} description={t('settings.prompts.pendingBody')} />}
                <TextArea
                  label={t('settings.prompts.editorLabel', { name: promptDetail.name })}
                  isLabelHidden
                  value={promptDraft}
                  onChange={setPromptDraft}
                  rows={26}
                  hasSpellCheck={false}
                />
              </VStack>
            )}
          </VStack>
        </LayoutContent>
      }
    />
  );
}
