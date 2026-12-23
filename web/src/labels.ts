/** The names of the things the service names by a key: how a publication changed an issue, and
 * how handling it stands. The words are messages (`common.change`, `common.issueStatus`). */
import { currentLocale, translate, type Locale } from './i18n/core';
import type { Change, Status } from './api';

type ChangeKey = `common.change.${Change}`;
type StatusKey = `common.issueStatus.${Status}`;

export function changeName(change: Change, locale: Locale = currentLocale()): string {
  return translate(locale, `common.change.${change}` as ChangeKey);
}

export function statusName(status: Status, locale: Locale = currentLocale()): string {
  return translate(locale, `common.issueStatus.${status}` as StatusKey);
}
