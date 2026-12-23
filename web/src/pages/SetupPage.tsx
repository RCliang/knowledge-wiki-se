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
import { api, type Coded, type DomainProfile, type ProfileDisplay, type ProfileDraft, type ProfilePreview, type ProfileStatus } from '../api';
import { editRelations, editTypes, relationText, shownTypeText, typeText } from '../setup';
import { useI18n } from '../i18n';

type Docs = Awaited<ReturnType<typeof api.getDocs>>;
/** A failure the service named, as a draft's recommendation reports it: its code when it gave
 * one, what the message was filled with, and the message. */
type NamedFailure = {code?: string; params?: Record<string, unknown>; message?: string};

export function SetupPage({ onOpenSettings, onOpenRun, onBrowse }: {
  onOpenSettings: () => void;
  onOpenRun: (id: string) => void;
  onBrowse: () => void;
}) {
  const { t, locale, format, describeError, describeCode } = useI18n();
  const [step, setStep] = useState(0);
  const [catalog, setCatalog] = useState<DomainProfile[]>([]);
  const [status, setStatus] = useState<ProfileStatus | null>(null);
  const [selected, setSelected] = useState('general');
  const [draft, setDraft] = useState<ProfileDraft | null>(null);
  const [docs, setDocs] = useState<Docs>([]);
  const [sample, setSample] = useState<string[]>([]);
  const [types, setTypes] = useState('');
  const [relations, setRelations] = useState('');
  const [typesTouched, setTypesTouched] = useState(false);
  // What the type text showed when the reader began to edit it: the lines left as they were shown
  // keep their saved descriptions when the draft is saved.
  const typesShown = useRef<ProfileDisplay | undefined>(undefined);
  const [relationsTouched, setRelationsTouched] = useState(false);
  const [preview, setPreview] = useState<ProfilePreview | null>(null);
  const [endpoint, setEndpoint] = useState('');
  const [modelName, setModelName] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [check, setCheck] = useState<Awaited<ReturnType<typeof api.checkModel>> | null>(null);
  const [busy, setBusy] = useState(false);
  // A failure is kept as what was raised or as what the service named it, not as text: it is said in
  // the language on show when it is shown, so it reads right after a language switch too.
  const [failure, setFailure] = useState<{raise: unknown} | NamedFailure | null>(null);
  const [syncSummary, setSyncSummary] = useState('');
  const [estimateConfirmed, setEstimateConfirmed] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const catalogLocale = useRef(false);
  const discovering = draft?.discovery?.status === 'running';
  const steps = [t('setup.step.model'), t('setup.step.domain'), t('setup.step.import'), t('setup.step.structure')];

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
    setTypesTouched(false);
    setRelationsTouched(false);
    setPreview(null);
    setEstimateConfirmed(false);
  };
  useEffect(() => {
    Promise.all([api.profiles(locale), api.profileStatus(locale), refreshDocs()])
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
      .catch((reason: unknown) => setFailure({raise: reason}));
    api.getSetupModel()
      .then((model) => { setEndpoint(model.base_url); setModelName(model.model); })
      .catch((reason: unknown) => setFailure({raise: reason}));
  }, []);
  // A language switch refreshes only the display copy: the catalog and the status come back in the
  // new language, while the draft, the step and everything the reader edited stay as they are.
  useEffect(() => {
    if (!catalogLocale.current) { catalogLocale.current = true; return; }
    let disposed = false;
    api.profiles(locale).then((list) => { if (!disposed) setCatalog(list); }).catch(() => undefined);
    api.profileStatus(locale).then((current) => { if (!disposed) setStatus(current); }).catch(() => undefined);
    return () => { disposed = true; };
  }, [locale]);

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
          if (next.discovery?.error) setFailure({code: next.discovery?.code, params: next.discovery?.params, message: next.discovery?.error});
        }
      } catch (reason) {
        if (!disposed) timer = window.setTimeout(poll, 1500);
      }
    };
    void poll();
    return () => { disposed = true; window.clearTimeout(timer); };
  }, [discovering, draft?.draft_id, locale, describeCode]);

  async function action(fn: () => Promise<void>) {
    setFailure(null);
    setBusy(true);
    try { await fn(); }
    catch (reason) { setFailure({raise: reason}); }
    finally { setBusy(false); }
  }

  async function choose() {
    if (!draft || draft.profile.id !== selected) {
      const profile = catalog.find((item) => item.id === selected);
      if (!profile) throw new Error(t('setup.domain.selectRequired'));
      useDraft(await api.createDraft(profile.id, profile.version));
    }
    setStep(2);
  }

  async function saveTypes() {
    if (!draft) throw new Error(t('setup.structure.selectRequired'));
    let current = draft;
    let proposed = typesTouched ? editTypes(current.profile, types, locale, typesShown.current) : current.profile;
    if (relationsTouched) proposed = editRelations(proposed, relations, locale);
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
      catch (reason) { failed.push(t('setup.import.uploadFailed', { name: file.name, reason: describeError(reason) })); }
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
  // The draft's own display copy comes from the catalog entry of the same profile in the language
  // on show; the saved fields stand in when the id is not in the catalog.
  const draftDisplay = draft ? catalog.find((item) => item.id === draft.profile.id)?.display : undefined;
  const checkResult = (value: string) =>
    value === 'ok' ? t('setup.check.ok') : value === 'failed' ? t('setup.check.failed') : t('setup.check.unknown');
  return (
    <Layout height="fill" contentWidth={720} defaultHasDividers
      header={<LayoutHeader padding={4}>
        <VStack gap={3}>
          <HStack hAlign="between" vAlign="center" gap={2} wrap="wrap">
            <Heading level={2}>{status?.built ? t('setup.heading.revise') : t('setup.heading.create')}</Heading>
            <HStack gap={2} vAlign="center" wrap="wrap">
              <Button label={status?.built ? t('setup.action.browseExisting') : t('setup.action.browseDemo')} variant="ghost" onClick={onBrowse} />
              <Button label={t('common.action.back')} variant="secondary" isDisabled={busy || discovering || step === 0} onClick={() => setStep(step - 1)} />
              <Button label={step === 3 ? t('setup.action.buildNow') : t('common.action.continue')} variant="primary" isLoading={busy}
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
            {steps.map((label, index) => <Step key={label} step={index} label={label} isDisabled={index > step} />)}
          </Stepper>
        </VStack>
      </LayoutHeader>}
      content={<LayoutContent padding={4}>
        <VStack gap={4}>
          {failure && <Banner status="error" title={t('common.state.notCompleted')}
            description={'raise' in failure ? describeError(failure.raise) : describeCode(failure.code, failure.params, failure.message)} />}
          {status?.configuration_error && <Banner status="warning" title={t('setup.config.needsAttention')} description={status.configuration_error}
            endContent={<Button label={t('setup.action.advanced')} variant="secondary" onClick={onOpenSettings} />} />}
          {step === 0 && <>
            <Heading level={3}>{t('setup.model.heading')}</Heading>
            <Text color="secondary">{t('setup.model.hint')}</Text>
            <TextInput label={t('setup.model.endpoint')} value={endpoint} onChange={setEndpoint} />
            <TextInput label={t('setup.model.name')} value={modelName} onChange={setModelName} />
            <TextInput label={t('setup.model.apiKey')} type="password" value={apiKey} onChange={setApiKey} />
            <HStack gap={2} wrap="wrap">
              <Button label={t('setup.model.saveAndCheck')} isLoading={busy} isDisabled={!endpoint || !modelName}
                onClick={() => action(async () => {
                  const current = await api.saveSetupModel(endpoint, modelName, apiKey || undefined);
                  setEndpoint(current.base_url); setModelName(current.model); setApiKey('');
                  setCheck(await api.checkModel());
                })} />
              <Button label={t('setup.action.advanced')} variant="secondary" onClick={onOpenSettings} />
              <Button label={t('setup.model.checkCurrent')} variant="secondary" isDisabled={busy} onClick={() => action(async () => setCheck(await api.checkModel()))} />
            </HStack>
            {status?.read_only_config && <Banner status="warning" title={t('setup.model.readOnlyTitle')} description={t('setup.model.readOnlyBody')} />}
            {check && <Banner status={check.text === 'ok' && check.tools === 'ok' ? 'success' : 'warning'}
              title={check.model || t('setup.check.title')}
              description={[
                t('setup.check.text', { result: checkResult(check.text) }),
                t('setup.check.tools', { result: checkResult(check.tools) }),
                t('setup.check.vision'),
                ...(check.error ? [describeCode(check.error_code, undefined, check.error)] : []),
              ].join(t('common.misc.pairSeparator'))} />}
          </>}
          {step === 1 && <>
            <Heading level={3}>{t('setup.domain.heading')}</Heading>
            <RadioList label={t('setup.domain.listLabel')} value={selected} onChange={setSelected}>
              {catalog.map((profile) => <RadioListItem key={profile.id} value={profile.id} label={profile.display?.title ?? profile.title}
                description={Object.values(profile.display?.entity_types ?? profile.entity_types).slice(0, 4).join(t('common.misc.listSeparator'))} />)}
            </RadioList>
            {(current?.display?.examples ?? current?.examples ?? []).map((question) => <Text key={question} size="sm" color="secondary">{question}</Text>)}
            <Text color="secondary">{t('setup.domain.hint')}</Text>
          </>}
          {step === 2 && <>
            <Heading level={3}>{t('setup.import.heading')}</Heading>
            <Text color="secondary">{t('setup.import.hint')}</Text>
            <input type="file" ref={fileInput} multiple hidden accept=".txt,.md,.docx,.pdf,.xlsx,.pptx,.eml,.csv"
              onChange={(event) => { const files = event.target.files; void action(() => upload(files)); }} />
            <HStack gap={2} wrap="wrap">
              <Button label={t('setup.import.upload')} isDisabled={busy} onClick={() => fileInput.current?.click()} />
              <Button label={t('setup.import.previewSync')} variant="secondary" isDisabled={busy}
                onClick={() => action(async () => {
                  const result = await api.syncFeishu(true, true);
                  setSyncSummary(t('setup.import.syncSummary', {
                    added: result.added?.length ?? 0, modified: result.modified?.length ?? 0, deleted: result.deleted?.length ?? 0,
                  }));
                })} />
              {syncSummary && <Button label={t('setup.import.syncNow')} variant="secondary" isDisabled={busy}
                onClick={() => action(async () => { await api.syncFeishu(false, true); setSyncSummary(''); await refreshDocs(); })} />}
            </HStack>
            {syncSummary && <Text color="secondary">{syncSummary}</Text>}
            <Divider />
            <Text weight="semibold">{t('setup.import.readyDocuments', { n: format.number(docs.length) })}</Text>
            {docs.length === 0 && <Text color="secondary">{t('setup.import.empty')}</Text>}
            {docs.map((doc) => <HStack key={doc.doc_slug} hAlign="between" vAlign="center">
              <VStack gap={0.5}><Text>{doc.title || doc.doc_slug}</Text>
                {doc.pictures?.skipped ? <Text size="sm" color="secondary">{t('setup.import.picturesSkipped')}</Text> : null}
              </VStack>
              <Text size="sm" color="secondary">{doc.provider === 'local' ? t('common.provider.local') : t('common.provider.feishu')}</Text>
            </HStack>)}
          </>}
          {step === 3 && draft && <>
            <Heading level={3}>{t('setup.structure.heading')}</Heading>
            <Text color="secondary">{t('setup.structure.intro', { title: draftDisplay?.title ?? draft.profile.display?.title ?? draft.profile.title })}</Text>
            <VStack gap={1}>
              {docs.map((doc) => <CheckboxInput key={doc.doc_slug} label={doc.title || doc.doc_slug} value={sample.includes(doc.doc_slug)} isDisabled={discovering}
                onChange={(checked) => setSample((previous) => checked ? [...previous, doc.doc_slug] : previous.filter((slug) => slug !== doc.doc_slug))} />)}
              <HStack gap={2} wrap="wrap">
                <Button label={discovering ? t('setup.structure.discover.running') : t('setup.structure.discover.start')}
                  variant="secondary" isDisabled={busy || discovering || !sample.length}
                  onClick={() => action(recommend)} />
                {discovering && <Button label={t('setup.structure.discover.stop')} variant="secondary"
                  onClick={() => action(async () => useDraft(await api.cancelDiscovery(draft)))} />}
                {!discovering && draft.proposal && <Button label={t('setup.structure.discover.reset')} variant="ghost" isDisabled={busy}
                  onClick={() => action(async () => useDraft(await api.resetDiscovery(draft)))} />}
              </HStack>
            </VStack>
            {draft.proposal && <VStack gap={1}>
              <Text weight="semibold">{t('setup.structure.discover.evidence', { n: format.number(draft.proposal.sampled.length) })}</Text>
              {draft.proposal.evidence.map((item, index) => <Text key={index} size="sm" color="secondary">
                {[item.id, item.name !== item.id && item.name, item.doc_slug, item.quote].filter(Boolean).join(t('common.misc.pairSeparator'))}
              </Text>)}
            </VStack>}
            <TextArea label={t('setup.structure.typesLabel')}
              value={typesTouched ? types : shownTypeText(draft.profile, draftDisplay)} rows={9} isDisabled={discovering}
              onChange={(value) => {
                if (!typesTouched) typesShown.current = draftDisplay ?? draft.profile.display;
                setTypes(value); setTypesTouched(true); setPreview(null); setEstimateConfirmed(false);
              }} />
            <TextArea label={t('setup.structure.relationsLabel')} value={relations} rows={5} isDisabled={discovering}
              onChange={(value) => { setRelations(value); setRelationsTouched(true); setPreview(null); setEstimateConfirmed(false); }} />
            <Button label={t('setup.structure.previewImpact')} variant="secondary" isDisabled={busy || discovering} onClick={() => action(ensurePreview)} />
            {preview && <VStack gap={2}>
              <Divider />
              <Text weight="semibold">{t('setup.preview.heading')}</Text>
              <Text>{t('setup.preview.estimate', { n: format.number(preview.documents), tokens: format.number(preview.estimated_input_tokens) })}</Text>
              <Text size="sm" color="secondary">{t('setup.preview.timingHint')}</Text>
              <Text>{t('setup.preview.mode', { mode: preview.mode === 'full' ? t('build.kind.full') : t('setup.preview.modeIncremental') })}{t('common.misc.pairSeparator')}{t('setup.preview.affectedPages', { n: format.number(preview.affected_pages) })}</Text>
              {!!preview.removed_types.length && <Banner status="warning" title={t('setup.preview.removedTitle')}
                description={preview.removed_types.join(t('common.misc.listSeparator'))} />}
              {(preview.blocker_codes ?? preview.blockers.map((message): Coded => ({ code: '', message }))).map((blocker, index) =>
                <Banner key={index} status="warning" title={describeCode(blocker.code, blocker.params, blocker.message)} />)}
              <CheckboxInput label={t('setup.preview.confirm')} value={estimateConfirmed} onChange={setEstimateConfirmed} />
            </VStack>}
          </>}
        </VStack>
      </LayoutContent>}
    />
  );
}
