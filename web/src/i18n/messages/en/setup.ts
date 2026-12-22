/** The setup wizard (#/setup) and the copy the form checks in setup.ts use. */
import type { TranslationOf } from '../../core';
import type { setup as zhSetup } from '../zh/setup';

export const setup: TranslationOf<typeof zhSetup> = {
  heading: {
    create: 'Create a knowledge base',
    revise: 'Adjust the knowledge structure',
  },
  step: {
    model: 'Model connection',
    domain: 'Choose domain',
    import: 'Import documents',
    structure: 'Confirm structure',
  },
  action: {
    buildNow: 'Confirm and build',
    browseExisting: 'Browse existing knowledge',
    browseDemo: 'Browse the sample knowledge base',
    advanced: 'Advanced configuration',
  },
  config: {
    needsAttention: 'The domain profile needs attention',
  },
  model: {
    heading: 'Connect a model to organize your documents',
    hint: 'Works with any OpenAI-compatible API. The check only sends a sample text; it never reads your documents.',
    endpoint: 'Model endpoint',
    name: 'Model name',
    apiKey: 'API Key (leave empty to keep the current one)',
    saveAndCheck: 'Save model and check',
    checkCurrent: 'Check current model',
    readOnlyTitle: 'The configuration file is read-only',
    readOnlyBody: 'Model configuration has to be changed in the deployment environment.',
  },
  check: {
    title: 'Model check',
    text: 'Text: {result}',
    tools: 'Tool calls: {result}',
    vision: 'Images and streaming: not checked',
    ok: 'passed',
    failed: 'failed',
    unknown: 'unknown',
  },
  domain: {
    heading: 'What are your documents mainly about?',
    listLabel: 'Domain profile',
    hint: 'You can recommend more knowledge types from your documents later, or use the selected preset as it is.',
    selectRequired: 'Select a domain profile first.',
  },
  import: {
    heading: 'Import documents',
    hint: 'Supports PDF, Word, Markdown, plain text, Excel, PPT, email and CSV. With image transcription configured, images are sent to the matching model.',
    upload: 'Upload local documents',
    previewSync: 'Preview Feishu changes',
    syncNow: 'Sync to documents',
    syncSummary: 'Added {added} · Modified {modified} · Deleted {deleted}',
    readyDocuments: { one: '{n} document ready', other: '{n} documents ready' },
    empty: 'Upload or sync documents to continue.',
    picturesSkipped: 'Some images were not transcribed',
    uploadFailed: '{name}: {reason}',
  },
  structure: {
    heading: 'Confirm the knowledge structure',
    intro: '{title} · Choose the documents to include in the recommendation: the system samples at most 12 documents and 12,000 characters and sends them to the extraction model.',
    typesLabel: 'Entity types (one "ID: description" per line)',
    relationsLabel: 'Relation types (ID: source type -> target type)',
    previewImpact: 'Preview build impact',
    selectRequired: 'Select a domain first.',
    discover: {
      start: 'Recommend types and relations from the selected documents',
      running: 'Sampling for the recommendation…',
      stop: 'Stop recommendation',
      reset: 'Discard recommendation',
      evidence: { one: 'Recommendation evidence · {n} document sampled', other: 'Recommendation evidence · {n} documents sampled' },
    },
  },
  preview: {
    heading: 'Publication preview',
    estimate: {
      one: '{n} document · about {tokens} input tokens estimated (documents only, no tool round-trips)',
      other: '{n} documents · about {tokens} input tokens estimated (documents only, no tool round-trips)',
    },
    timingHint: 'How long the first build takes depends on the model, the concurrency and the documents; the actual time is recorded in the run details.',
    mode: 'Mode: {mode}',
    modeIncremental: 'Incremental or configuration update',
    affectedPages: { one: '{n} existing page', other: '{n} existing pages' },
    removedTitle: 'Types you remove are kept in earlier Git versions',
    confirm: 'Confirm this preview and publish the knowledge base with the selected structure',
  },
  edit: {
    typeIdInvalid: 'Type IDs must be unique and consist of lowercase letters, digits, underscores or hyphens.',
    typesEmpty: 'Keep at least one knowledge type.',
    relationInvalid: 'Use unique relation IDs in the form "ID: source type -> target type".',
    relationUnknownType: 'Relation {id} references an unknown type.',
  },
};
