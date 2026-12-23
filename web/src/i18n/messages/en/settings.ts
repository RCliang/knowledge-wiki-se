/** System configuration and Prompt management (#/settings). */
import type { TranslationOf } from '../../core';
import type { settings as zhSettings } from '../zh/settings';

export const settings: TranslationOf<typeof zhSettings> = {
  header: {
    title: 'System configuration and Prompt management',
    tabConfig: 'Core configuration (config.yaml)',
    tabPrompts: 'Custom Prompts',
    tabIntegrations: 'Channels and integrations',
    saveConfig: 'Save configuration',
  },
  state: {
    saveOrLoadFailed: 'Saving or loading failed',
  },
  config: {
    loadExample: 'Load example configuration',
    exampleLoaded: 'Example loaded. Review the settings, then click “Save configuration” to apply them.',
    infoTitle: 'Edited as written: comments and order are kept',
    infoBody: "api_key, app_secret, verification_token, mcp_token and mcp_operate_token show as '********'; leave one unchanged and the secret it stands for stays in use. Before every save the previous version is kept as a backup in the same folder (config.yaml.bak, only the latest one); change workspace / raw_dir / prompts_dir in the startup configuration file instead.",
    loading: 'Loading configuration…',
    editorLabel: 'config.yaml contents (edit as written; custom entity_types, model routing and Feishu sync sources are supported)',
    savedToast: 'The configuration was saved and the scheduler hot-reloaded.',
  },
  prompts: {
    listLabel: 'Prompt templates',
    restoreBuiltin: 'Restore built-in default',
    saveOverride: 'Save Prompt override',
    overridden: 'Overridden (custom folder)',
    builtin: 'Built-in default',
    hint: 'Saved changes are written to the custom prompts folder of the workspace; the built-in default templates of the project are not touched.',
    pendingTitle: 'Changes awaiting publication',
    pendingBody: 'The published knowledge base still runs on the rules of its own version. Preview and confirm the changes in Domain & structure.',
    editorLabel: 'Edit {name}.md',
    savedToast: 'The Prompt override was saved: {name}.md',
  },
};
