/** Numbers, dates and lengths of time, in the language on show. */
import { currentLocale, translate, type Locale, type MessageKey } from './core';

const tag = (locale: Locale) => (locale === 'zh' ? 'zh-CN' : 'en-US');

export function formatNumber(value: number, locale: Locale = currentLocale()): string {
  return value.toLocaleString(tag(locale));
}

/** A moment in time, as its day and its time of day. */
export function formatDateTime(value: string | number | Date, locale: Locale = currentLocale()): string {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return typeof value === 'string' ? value : '';
  return date.toLocaleString(tag(locale), { dateStyle: 'medium', timeStyle: 'short' });
}

/** The day alone. */
export function formatDate(value: string | number | Date, locale: Locale = currentLocale()): string {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return typeof value === 'string' ? value : '';
  return date.toLocaleDateString(tag(locale), { dateStyle: 'medium' });
}

/** A length of time as a reader would say it: under a second, seconds, minutes and seconds, hours
 * and minutes. Chinese pads the seconds the way a clock does; English does not. */
export function formatDuration(seconds: number, locale: Locale = currentLocale()): string {
  const whole = Math.max(0, Math.round(seconds));
  if (whole === 0) return translate(locale, 'common.duration.under');
  const s = whole < 60 ? String(whole) : locale === 'zh' ? String(whole % 60).padStart(2, '0') : String(whole % 60);
  if (whole < 60) return translate(locale, 'common.duration.seconds', { s });
  const minutes = Math.floor(whole / 60);
  if (minutes < 60) {
    return whole % 60
      ? translate(locale, 'common.duration.minutesSeconds', { m: minutes, s })
      : translate(locale, 'common.duration.minutes', { m: minutes });
  }
  const h = Math.floor(minutes / 60);
  return minutes % 60
    ? translate(locale, 'common.duration.hoursMinutes', { h, m: minutes % 60 })
    : translate(locale, 'common.duration.hours', { h });
}

/** A number of things with the word for them, as `3 documents`. The message takes `{n}`
 * and, in English, may have a form of its own for one. */
export function formatCount<Key extends MessageKey>(key: Key, n: number, locale: Locale = currentLocale()): string {
  return translate(locale, key, { n } as never);
}
