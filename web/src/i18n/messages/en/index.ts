/** English copy: one file per feature, as in messages/zh, with the same keys. Every file is
 * checked against its Chinese counterpart when the project is built. */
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

export const en = {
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
};
