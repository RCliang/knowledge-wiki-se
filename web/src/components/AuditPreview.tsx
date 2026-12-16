import { useEffect, useRef, useState } from 'react';
import { Button } from '@astryxdesign/core/Button';
import { Text } from '@astryxdesign/core/Text';
import { TextArea } from '@astryxdesign/core/TextArea';
import { FileInput } from '@astryxdesign/core/FileInput';
import { Heading } from '@astryxdesign/core/Heading';
import { Grid } from '@astryxdesign/core/Grid';
import { HStack, VStack } from '@astryxdesign/core/Stack';
import { Card } from '@astryxdesign/core/Card';
import { Banner } from '@astryxdesign/core/Banner';
import { List, ListItem } from '@astryxdesign/core/List';
import { api, type AuditReport, type ConflictsResponse } from '../api';

const kinds = {new: '疑似新冲突', existing: '已有争议', consistent: '符合现行口径', change: '拟变更决策', unknown: '待核对'};
const modes = {replay: '示例报告回放', retrieval: '仅展示检索证据 · 尚未判断冲突', model: '模型审计 · 请核对原文'};

export function AuditPreview({data}: {data: ConflictsResponse}) {
  const [draft, setDraft] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [report, setReport] = useState<AuditReport>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [selected, setSelected] = useState(0);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);

  function edit(value: string) {
    controller.current?.abort();
    setBusy(false);
    setReport(undefined);
    setDraft(value);
    setError('');
    setCopied(false);
  }

  async function run(replay = false, retrieve = false) {
    const text = replay ? data.sample : draft;
    if (replay) setFile(null);
    edit(text);
    setBusy(true);
    const c = new AbortController();
    controller.current = c;
    try {
      const result = await api.preview(text, replay, retrieve, c.signal);
      if (!c.signal.aborted) {
        setSelected(0);
        setReport(result);
      }
    } catch (err) {
      if (!c.signal.aborted) setError(String(err));
    } finally {
      if (!c.signal.aborted) setBusy(false);
    }
  }

  async function copy() {
    if (!report) return;
    const lines = report.rows.map(row => [
      kinds[row.kind] + ' · ' + row.claim, row.reason,
      ...row.sources.map(src => src.title + ' L' + src.source_line + ' — ' + src.quote),
    ].join('\n'));
    try {
      await navigator.clipboard.writeText([modes[report.mode], report.revision, ...lines].join('\n\n'));
      setCopied(true);
    } catch {
      setError('无法使用剪贴板，请在安全连接或 localhost 上重试');
    }
  }

  const row = report?.rows[selected];
  return <VStack gap={4}>
    <HStack hAlign="between" wrap="wrap" vAlign="center" gap={2}>
      <Heading level={3}>评审前检查 · Diff Audit</Heading>
      {data.demo && !data.decision_version && <Button label="试用示例 PRD" variant="secondary" onClick={() => run(true)} />}
    </HStack>
    <TextArea label="待评审草稿" placeholder="粘贴 PRD 或评审纪要，建议每条规则单独一行" rows={4}
      value={draft} onChange={v => {setFile(null); edit(v);}} />
    <FileInput label="读取本地文本" isLabelHidden placeholder="选择 Markdown 或 TXT 文件" accept=".md,.txt,.markdown"
      maxSize={120000} value={file} onChange={async value => {
        const f = Array.isArray(value) ? value[0] : value;
        setFile(f);
        edit('');
        if (f) {
          try { edit(await f.text()); } catch { setError('文件读取失败'); }
        }
      }} />
    <Text color="secondary" size="sm">实时检查会向配置的问答模型发送草稿片段和候选证据。仅检索不调用模型。最多 3 万字，检查前 12 个片段，每段最多 600 字，不写入知识库。</Text>
    <HStack gap={2} wrap="wrap" vAlign="center">
      <Button label={busy ? '检查中…' : '实时检查'} isDisabled={busy || !draft.trim() || draft.length > 30000} onClick={() => run()} />
      <Button label="仅检索证据" variant="secondary" isDisabled={busy || !draft.trim() || draft.length > 30000} onClick={() => run(false, true)} />
      {busy && <Button label="取消" variant="ghost" onClick={() => edit(draft)} />}
      {report && <Button label={copied ? '已复制' : '复制评审意见'} variant="secondary" onClick={copy} />}
    </HStack>
    {error && <Banner status="error" title={error} />}
    {report && <>
      <Banner status={report.mode === 'retrieval' ? 'warning' : 'info'} title={modes[report.mode]}
        description={'已判断 ' + report.checked + ' · 未判断 ' + report.unchecked + '（含跳过 ' + report.skipped + '） · 基线 ' + report.revision.slice(0, 16) + ' · 裁决版本 ' + report.decision_version} />
      {row && <>
        <Heading level={3}>{row.title}</Heading>
        <Grid columns={{minWidth: 280, max: 2}} gap={3}>
          <Card variant="yellow" padding={4}>
            <VStack gap={3}><Text color="secondary" weight="semibold">A　待评审草稿</Text>
              <Heading level={4}>{row.claim}</Heading><Text>{row.reason}</Text></VStack>
          </Card>
          <Card variant="blue" padding={4}>
            <VStack gap={3}><Text color="secondary" weight="semibold">B　已发布原文</Text>
              {!row.sources.length && <Text>暂无可核对的原文</Text>}
              {row.sources.map(src => <VStack key={src.doc_slug + ':' + src.source_line} gap={1}>
                <Text color="secondary" size="sm">{src.title} · 第 {src.source_line} 行</Text>
                <Text weight="semibold">{src.quote}</Text>
              </VStack>)}
            </VStack>
          </Card>
        </Grid>
      </>}
      <List hasDividers>
        {report.rows.map((r, i) => <ListItem key={i} label={r.title} description={r.reason}
          endContent={<Text weight="semibold">{kinds[r.kind]}</Text>} isSelected={i === selected}
          onClick={() => setSelected(i)} />)}
      </List>
    </>}
  </VStack>;
}
