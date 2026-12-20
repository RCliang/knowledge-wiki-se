import { useEffect, useRef, useState } from 'react';
import { Layout, LayoutContent, LayoutHeader } from '@astryxdesign/core/Layout';
import { HStack, VStack } from '@astryxdesign/core/Stack';
import { Heading } from '@astryxdesign/core/Heading';
import { Text } from '@astryxdesign/core/Text';
import { Button } from '@astryxdesign/core/Button';
import { Banner } from '@astryxdesign/core/Banner';
import { Step, Stepper } from '@astryxdesign/core/Stepper';
import { RadioList, RadioListItem } from '@astryxdesign/core/RadioList';
import { CheckboxInput } from '@astryxdesign/core/CheckboxInput';
import { TextInput } from '@astryxdesign/core/TextInput';
import { TextArea } from '@astryxdesign/core/TextArea';
import { Divider } from '@astryxdesign/core/Divider';
import { api, type DomainProfile, type ProfileDraft, type ProfilePreview, type ProfileStatus } from '../api';
import { editRelations, editTypes, relationText, typeText } from '../setup';

const STEPS = ['模型连接', '选择领域', '导入资料', '确认结构'];
type Docs = Awaited<ReturnType<typeof api.getDocs>>;

export function SetupPage({ onOpenSettings, onOpenRun, onBrowse }: {
  onOpenSettings: () => void;
  onOpenRun: (id: string) => void;
  onBrowse: () => void;
}) {
  const [step, setStep] = useState(0);
  const [catalog, setCatalog] = useState<DomainProfile[]>([]);
  const [status, setStatus] = useState<ProfileStatus | null>(null);
  const [selected, setSelected] = useState('general');
  const [draft, setDraft] = useState<ProfileDraft | null>(null);
  const [docs, setDocs] = useState<Docs>([]);
  const [sample, setSample] = useState<string[]>([]);
  const [types, setTypes] = useState('');
  const [relations, setRelations] = useState('');
  const [relationsTouched, setRelationsTouched] = useState(false);
  const [preview, setPreview] = useState<ProfilePreview | null>(null);
  const [endpoint, setEndpoint] = useState('');
  const [modelName, setModelName] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [check, setCheck] = useState<Awaited<ReturnType<typeof api.checkModel>> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [syncSummary, setSyncSummary] = useState('');
  const [estimateConfirmed, setEstimateConfirmed] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const discovering = draft?.discovery?.status === 'running';

  const refreshDocs = async () => {
    const records = (await api.getDocs()).filter((record) => record.status !== 'deleted');
    setDocs(records);
    setSample(records.slice(0, 12).map((record) => record.doc_slug));
  };
  const useDraft = (next: ProfileDraft) => {
    setDraft(next);
    setSelected(next.profile.id);
    setTypes(typeText(next.profile));
    setRelations(relationText(next.profile));
    setRelationsTouched(false);
    setPreview(null);
    setEstimateConfirmed(false);
  };
  useEffect(() => {
    Promise.all([api.profiles(), api.profileStatus(), refreshDocs()])
      .then(([list, current]) => {
        setCatalog(list);
        setStatus(current);
        if (current.draft) {
          useDraft(current.draft);
          setStep(current.draft.discovery?.status === 'running' ? 3 : 2);
        } else if (current.configured || current.active) {
          setSelected((current.active ?? current.configured)!.id);
        }
      })
      .catch((reason: unknown) => setError(String(reason)));
    api.getSetupModel()
      .then((model) => { setEndpoint(model.base_url); setModelName(model.model); })
      .catch((reason: unknown) => setError(String(reason)));
  }, []);

  useEffect(() => {
    if (!discovering || !draft) return;
    let disposed = false;
    let timer: number | undefined;
    const poll = async () => {
      try {
        const next = await api.getDraft(draft.draft_id);
        if (disposed) return;
        if (next.discovery?.status === 'running') {
          timer = window.setTimeout(poll, 500);
        } else {
          useDraft(next);
          if (next.discovery?.error) setError(next.discovery.error);
        }
      } catch (reason) {
        if (!disposed) timer = window.setTimeout(poll, 1500);
      }
    };
    void poll();
    return () => { disposed = true; window.clearTimeout(timer); };
  }, [discovering, draft?.draft_id]);

  async function action(fn: () => Promise<void>) {
    setError('');
    setBusy(true);
    try { await fn(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(false); }
  }

  async function choose() {
    if (!draft || draft.profile.id !== selected) {
      const profile = catalog.find((item) => item.id === selected);
      if (!profile) throw new Error('请选择领域配置。');
      useDraft(await api.createDraft(profile.id, profile.version));
    }
    setStep(2);
  }

  async function saveTypes() {
    if (!draft) throw new Error('请选择领域。');
    let current = draft;
    let proposed = editTypes(current.profile, types);
    if (relationsTouched) proposed = editRelations(proposed, relations);
    if (typeText(proposed) !== typeText(current.profile) || relationText(proposed) !== relationText(current.profile)) {
      current = await api.updateDraft(current, proposed);
      useDraft(current);
    }
    return current;
  }

  async function ensurePreview() {
    const current = await saveTypes();
    const result = await api.previewProfile(current);
    setPreview(result);
    setEstimateConfirmed(false);
  }

  async function upload(files: FileList | null) {
    if (!files?.length) return;
    const failed: string[] = [];
    for (const file of Array.from(files)) {
      try { await api.uploadDoc(file); }
      catch (reason) { failed.push(`${file.name}：${String(reason)}`); }
    }
    await refreshDocs();
    setPreview(null);
    if (fileInput.current) fileInput.current.value = '';
    if (failed.length) throw new Error(failed.join('\n'));
  }

  async function recommend() {
    const current = await saveTypes();
    const job = await api.discover(current, sample);
    setDraft({ ...current, discovery: {job_id: job.job_id, status: job.status} });
    setPreview(null);
  }

  const current = catalog.find((item) => item.id === selected);
  return (
    <Layout height="fill" contentWidth={720} defaultHasDividers
      header={<LayoutHeader padding={4}>
        <VStack gap={3}>
          <HStack hAlign="between" vAlign="center" gap={2} wrap="wrap">
            <Heading level={2}>{status?.built ? '调整知识结构' : '创建知识库'}</Heading>
            <HStack gap={2} vAlign="center" wrap="wrap">
              <Button label={status?.built ? "浏览已有知识" : "浏览示例知识库"} variant="ghost" onClick={onBrowse} />
              <Button label="上一步" variant="secondary" isDisabled={busy || discovering || step === 0} onClick={() => setStep(step - 1)} />
              <Button label={step === 3 ? '确认并构建' : '继续'} variant="primary" isLoading={busy}
                isDisabled={discovering || (step === 2 && docs.length === 0) || (step === 3 && (!preview || !estimateConfirmed || !!preview.blockers.length))}
                onClick={() => action(async () => {
                  if (step === 0) setStep(1);
                  if (step === 1) await choose();
                  if (step === 2) setStep(3);
                  if (step === 3 && draft && preview) {
                    const result = await api.applyProfile(draft, preview);
                    onOpenRun(result.run_id);
                  }
                })} />
            </HStack>
          </HStack>
          <Stepper activeStep={step} onStepClick={(index) => { if (index < step && !busy && !discovering) setStep(index); }}>
            {STEPS.map((label, index) => <Step key={label} step={index} label={label} isDisabled={index > step} />)}
          </Stepper>
        </VStack>
      </LayoutHeader>}
      content={<LayoutContent padding={4}>
        <VStack gap={4}>
          {error && <Banner status="error" title="操作未完成" description={error} />}
          {status?.configuration_error && <Banner status="warning" title="领域配置需要修正" description={status.configuration_error}
            endContent={<Button label="高级配置" variant="secondary" onClick={onOpenSettings} />} />}
          {step === 0 && <>
            <Heading level={3}>连接用于整理资料的模型</Heading>
            <Text color="secondary">支持 OpenAI 兼容接口。检测只发送测试文本，不读取你的资料。</Text>
            <TextInput label="模型接口地址" value={endpoint} onChange={setEndpoint} />
            <TextInput label="模型名称" value={modelName} onChange={setModelName} />
            <TextInput label="API Key（留空沿用现有配置）" type="password" value={apiKey} onChange={setApiKey} />
            <HStack gap={2} wrap="wrap">
              <Button label="保存模型并检测" isLoading={busy} isDisabled={!endpoint || !modelName}
                onClick={() => action(async () => {
                  const current = await api.saveSetupModel(endpoint, modelName, apiKey || undefined);
                  setEndpoint(current.base_url); setModelName(current.model); setApiKey('');
                  setCheck(await api.checkModel());
                })} />
              <Button label="高级配置" variant="secondary" onClick={onOpenSettings} />
              <Button label="检测当前模型" variant="secondary" isDisabled={busy} onClick={() => action(async () => setCheck(await api.checkModel()))} />
            </HStack>
            {status?.read_only_config && <Banner status="warning" title="配置文件只读" description="模型配置需要在部署环境中修改。" />}
            {check && <Banner status={check.text === 'ok' && check.tools === 'ok' ? 'success' : 'warning'}
              title={check.model || '模型检测'} description={`文本：${check.text} · 工具调用：${check.tools} · 图片与流式：未检测${check.error ? ' · ' + check.error : ''}`} />}
          </>}
          {step === 1 && <>
            <Heading level={3}>你的资料主要关于什么？</Heading>
            <RadioList label="领域配置" value={selected} onChange={setSelected}>
              {catalog.map((profile) => <RadioListItem key={profile.id} value={profile.id} label={profile.title}
                description={Object.values(profile.entity_types).slice(0, 4).join('、')} />)}
            </RadioList>
            {current?.examples.map((question) => <Text key={question} size="sm" color="secondary">{question}</Text>)}
            <Text color="secondary">可以稍后根据资料推荐更多知识类型，或直接使用所选预设。</Text>
          </>}
          {step === 2 && <>
            <Heading level={3}>导入资料</Heading>
            <Text color="secondary">支持 PDF、Word、Markdown、纯文本、Excel、PPT、邮件和 CSV。配置图片转写后，图片会发送到对应模型。</Text>
            <input type="file" ref={fileInput} multiple hidden accept=".txt,.md,.docx,.pdf,.xlsx,.pptx,.eml,.csv"
              onChange={(event) => { const files = event.target.files; void action(() => upload(files)); }} />
            <HStack gap={2} wrap="wrap">
              <Button label="上传本地文档" isDisabled={busy} onClick={() => fileInput.current?.click()} />
              <Button label="预览飞书变更" variant="secondary" isDisabled={busy}
                onClick={() => action(async () => {
                  const result = await api.syncFeishu(true, true);
                  setSyncSummary(`新增 ${result.added?.length ?? 0} · 修改 ${result.modified?.length ?? 0} · 删除 ${result.deleted?.length ?? 0}`);
                })} />
              {syncSummary && <Button label="同步到语料" variant="secondary" isDisabled={busy}
                onClick={() => action(async () => { await api.syncFeishu(false, true); setSyncSummary(''); await refreshDocs(); })} />}
            </HStack>
            {syncSummary && <Text color="secondary">{syncSummary}</Text>}
            <Divider />
            <Text weight="semibold">{docs.length} 份待用资料</Text>
            {docs.length === 0 && <Text color="secondary">上传或同步资料后即可继续。</Text>}
            {docs.map((doc) => <HStack key={doc.doc_slug} hAlign="between" vAlign="center">
              <VStack gap={0.5}><Text>{doc.title || doc.doc_slug}</Text>
                {doc.pictures?.skipped ? <Text size="sm" color="secondary">部分图片未转写</Text> : null}
              </VStack>
              <Text size="sm" color="secondary">{doc.provider === 'local' ? '本地' : '飞书'}</Text>
            </HStack>)}
          </>}
          {step === 3 && draft && <>
            <Heading level={3}>确认知识结构</Heading>
            <Text color="secondary">{draft.profile.title} · 选择需要参与推荐的资料，系统最多抽样 12 篇、12,000 字符，并发送到提取模型。</Text>
            <VStack gap={1}>
              {docs.map((doc) => <CheckboxInput key={doc.doc_slug} label={doc.title || doc.doc_slug} value={sample.includes(doc.doc_slug)} isDisabled={discovering}
                onChange={(checked) => setSample((previous) => checked ? [...previous, doc.doc_slug] : previous.filter((slug) => slug !== doc.doc_slug))} />)}
              <HStack gap={2} wrap="wrap">
                <Button label={discovering ? '正在抽样推荐…' : '根据选中资料推荐类型和关系'}
                  variant="secondary" isDisabled={busy || discovering || !sample.length}
                  onClick={() => action(recommend)} />
                {discovering && <Button label="停止推荐" variant="secondary"
                  onClick={() => action(async () => useDraft(await api.cancelDiscovery(draft)))} />}
                {!discovering && draft.proposal && <Button label="撤回推荐" variant="ghost" isDisabled={busy}
                  onClick={() => action(async () => useDraft(await api.resetDiscovery(draft)))} />}
              </HStack>
            </VStack>
            {draft.proposal && <VStack gap={1}>
              <Text weight="semibold">推荐依据 · 抽样 {draft.proposal.sampled.length} 份</Text>
              {draft.proposal.evidence.map((item, index) => <Text key={index} size="sm" color="secondary">
                {item.id} · {item.name} · {item.doc_slug} · {item.quote}
              </Text>)}
            </VStack>}
            <TextArea label="实体类型（每行 ID: 说明）" value={types} rows={9} isDisabled={discovering}
              onChange={(value) => { setTypes(value); setPreview(null); setEstimateConfirmed(false); }} />
            <TextArea label="关系类型（ID: 来源类型 -> 目标类型）" value={relations} rows={5} isDisabled={discovering}
              onChange={(value) => { setRelations(value); setRelationsTouched(true); setPreview(null); setEstimateConfirmed(false); }} />
            <Button label="预览构建影响" variant="secondary" isDisabled={busy || discovering} onClick={() => action(ensurePreview)} />
            {preview && <VStack gap={2}>
              <Divider />
              <Text weight="semibold">发布预览</Text>
              <Text>资料 {preview.documents} 份 · 预计输入约 {preview.estimated_input_tokens.toLocaleString()} Token（仅资料，不含工具往返）</Text>
              <Text size="sm" color="secondary">首次构建耗时取决于模型、并发与资料内容，实际时间在运行详情中记录。</Text>
              <Text>执行方式：{preview.mode === 'full' ? '全量构建' : '增量或配置更新'} · 现有页面 {preview.affected_pages} 个</Text>
              {!!preview.removed_types.length && <Banner status="warning" title="确认移除的旧类型将保留在历史 Git 版本中" description={preview.removed_types.join('、')} />}
              {preview.blockers.map((message) => <Banner key={message} status="warning" title={message} />)}
              <CheckboxInput label="确认此预览，按所选结构发布知识库" value={estimateConfirmed} onChange={setEstimateConfirmed} />
            </VStack>}
          </>}
        </VStack>
      </LayoutContent>}
    />
  );
}
