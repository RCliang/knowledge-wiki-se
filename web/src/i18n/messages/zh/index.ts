/** 中文文案：按功能分文件，这里是目录。新增功能时在这里登记，英文目录保持相同的键。 */
import { app } from './app';
import { build } from './build';
import { common } from './common';
import { conflicts } from './conflicts';
import { errors } from './errors';
import { history } from './history';
import { integrations } from './integrations';
import { overview } from './overview';
import { query } from './query';
import { runs } from './runs';
import { settings } from './settings';
import { setup } from './setup';
import { source } from './source';
import { wiki } from './wiki';

export const zh = {
  app,
  build,
  common,
  conflicts,
  errors,
  history,
  integrations,
  overview,
  query,
  runs,
  settings,
  setup,
  source,
  wiki,
} as const;
