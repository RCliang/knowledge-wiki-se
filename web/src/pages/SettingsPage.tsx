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
import { IntegrationsPanel } from '../components/IntegrationsPanel';

export function SettingsPage({ isHidden = false }: { isHidden?: boolean }) {
  const showToast = useToast();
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
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingConfig(false);
    }
  }, []);

  const loadPromptsList = useCallback(async () => {
    try {
      const list = await api.listPrompts();
      setPromptNames(list);
      if (list.length > 0 && !selectedPrompt) {
        setSelectedPrompt(list[0]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, [selectedPrompt]);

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
        if (!cancelled) setError(err.message);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedPrompt]);

  // The file goes back as it is edited, so that comments and layout stay; the service checks it
  // before writing anything.
  const handleSaveConfig = async () => {
    setSavingConfig(true);
    setError(null);
    try {
      const saved = await api.saveConfig(configYaml);
      setConfigYaml(saved.text);
      showToast({ body: '配置已保存并热更新调度器' });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingConfig(false);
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
      showToast({ body: `Prompt 覆盖已保存：${selectedPrompt}.md` });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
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
          <HStack hAlign="between" vAlign="center">
            <HStack gap={2} vAlign="center">
              <Heading level={2}>系统配置与 Prompt 管理</Heading>
              <HStack gap={1}>
                <Button
                  label="核心配置 (config.yaml)"
                  size="sm"
                  variant={activeTab === 'config' ? 'primary' : 'secondary'}
                  onClick={() => setActiveTab('config')}
                />
                <Button
                  label="自定义 Prompt"
                  size="sm"
                  variant={activeTab === 'prompts' ? 'primary' : 'secondary'}
                  onClick={() => setActiveTab('prompts')}
                />
                <Button
                  label="渠道与集成"
                  size="sm"
                  variant={activeTab === 'integrations' ? 'primary' : 'secondary'}
                  onClick={() => setActiveTab('integrations')}
                />
              </HStack>
            </HStack>
            {activeTab === 'config' ? (
              <Button
                label="保存配置"
                variant="primary"
                size="sm"
                isLoading={savingConfig}
                onClick={handleSaveConfig}
              />
            ) : activeTab === 'prompts' ? (
              <HStack gap={2}>
                {promptDetail && (
                  <Button
                    label="恢复内置默认"
                    variant="secondary"
                    size="sm"
                    onClick={() => setPromptDraft(promptDetail.builtin)}
                  />
                )}
                <Button
                  label="保存 Prompt 覆盖"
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
          <LayoutPanel width={260} hasDivider padding={3} label="Prompt 模板列表">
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
            {error && <Banner status="error" title="保存或加载失败" description={error} isDismissable onDismiss={() => setError(null)} />}

            {activeTab === 'config' && (
              <VStack gap={3}>
                <Banner
                  status="info"
                  title="按文件原文编辑，注释和顺序都会保留"
                  description="api_key、app_secret、verification_token、mcp_token、mcp_operate_token 显示为 '********'，不改动它就会沿用原来的密钥。每次保存前，上一版会在同目录留一份备份（config.yaml.bak，只留最近一份）；workspace / raw_dir / prompts_dir 请在启动配置文件中修改。"
                />
                {loadingConfig ? (
                  <HStack hAlign="center" padding={6}>
                    <Spinner label="加载配置..." />
                  </HStack>
                ) : (
                  <TextArea
                    label="config.yaml 内容（按原文编辑，支持自定义 entity_types、模型路由与飞书同步源）"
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
                    label={promptDetail.overridden ? '已覆盖（自定义目录）' : '内置默认'}
                    variant={promptDetail.overridden ? 'yellow' : 'neutral'}
                  />
                </HStack>
                <Text size="sm" color="secondary">
                  修改并保存后将写入工作区的自定义 prompts 目录，不会破坏项目内置默认模板。
                </Text>
                {promptDetail.pending && <Banner status="warning" title="改动待发布" description="当前已发布知识库仍使用对应版本的规则。请在领域与结构中预览并确认变更。" />}
                <TextArea
                  label={`编辑 ${promptDetail.name}.md`}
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
