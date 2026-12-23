/** The language the workbench is shown in, for every page.
 *
 * `I18nProvider` keeps the reader's choice, writes it to `html.lang` and the page title, and hands
 * the design system the same locale so that its own component strings follow. Pages read the copy
 * with `useI18n()`: `t` for a message, `format` for numbers, dates and lengths of time, and
 * `describeError` for what the service said when it refused. */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { InternationalizationProvider } from '@astryxdesign/core/i18n';
import zhCN from '@astryxdesign/core/locales/zh-CN.generated.js';
import { ApiError } from '../apiError';
import {
  activateLocale,
  arrivingLocale,
  currentLocale,
  htmlLang,
  lookup,
  translate,
  LOCALE_KEY,
  type Locale,
  type MessageKey,
  type ParamsOf,
  type ParamsRest,
} from './core';
import { formatDate, formatDateTime, formatDuration, formatNumber } from './format';

export * from './core';
export * from './format';

/** What `t` takes after the key: the placeholders when the message has some, nothing otherwise. */
type BoundRest<Key extends MessageKey> = ParamsRest<Key> extends [params?: infer P]
  ? [params?: P]
  : [params: ParamsOf<Key>];

/** A message of the language on show, by its key in the Chinese catalog. */
export type BoundTranslate = <Key extends MessageKey>(key: Key, ...rest: BoundRest<Key>) => string;

export interface I18nValue {
  locale: Locale;
  /** Shows the workbench in a language and keeps that choice for the next visit. */
  setLocale: (locale: Locale) => void;
  t: BoundTranslate;
  format: {
    number: typeof formatNumber;
    dateTime: typeof formatDateTime;
    date: typeof formatDate;
    duration: typeof formatDuration;
  };
  /** What an error says, in the language on show: the copy for its code when there is one, else
   * the message the service or the browser sent. */
  describeError: (error: unknown) => string;
  /** What an error the service named by a code says: its copy in the language on show when there is
   * one, else what the service sent. */
  describeCode: (code: string | null | undefined, params?: Record<string, unknown> | null,
                 fallback?: string | null) => string;
}

const I18nContext = createContext<I18nValue | null>(null);

/** What an error the service named says in a language: the copy for its code, else the message
 * the service sent with it. */
export function describeCodeIn(code: string | null | undefined, params: Record<string, unknown> | null | undefined,
                               fallback: string | null | undefined, locale: Locale): string {
  const said = code ? lookup(locale, `errors.${code}`, plain(params)) : null;
  return said ?? fallback ?? (code ? code : translate(locale, 'errors.unknown'));
}

/** What an error says in a language. */
export function describeErrorIn(error: unknown, locale: Locale): string {
  if (error instanceof ApiError) return describeCodeIn(error.code, error.params, error.message, locale);
  return error instanceof Error ? error.message : String(error);
}

function plain(params: Record<string, unknown> | null | undefined): Record<string, string | number> {
  return Object.fromEntries(
    Object.entries(params ?? {}).map(([key, value]) => [key, typeof value === 'number' ? value : String(value)]),
  );
}

/** A stream event of the service that carries an error, as the page shows errors. */
export function errorOfEvent(event: Record<string, unknown>): ApiError {
  return ApiError.of(event) ?? new ApiError(String(event.error ?? ''));
}

export function I18nProvider({ children }: { children: ReactNode }) {
  // The language saved on an earlier visit, else the first of the browser's this app speaks.
  const [locale, setLocaleState] = useState<Locale>(() =>
    arrivingLocale(typeof navigator === 'undefined' ? [] : (navigator.languages ?? [])),
  );

  useEffect(() => {
    // The document says which language it is in, for assistive technology and for search.
    document.documentElement.lang = htmlLang(locale);
    document.title = translate(locale, 'app.title');
  }, [locale]);

  // The same function from one language to the next, so that a loader which keeps it among its
  // dependencies does not load again, and lose what was typed, when the reader switches. Each says
  // an error in the language on show at the time.
  const describeError = useCallback((error: unknown) => describeErrorIn(error, currentLocale()), []);
  const describeCode = useCallback(
    (code: string | null | undefined, params?: Record<string, unknown> | null, fallback?: string | null) =>
      describeCodeIn(code, params, fallback, currentLocale()),
    [],
  );

  const setLocale = useCallback((next: Locale) => {
    activateLocale(next);
    try {
      localStorage.setItem(LOCALE_KEY, next);
    } catch {
      // storage unavailable: the choice lasts this visit
    }
    setLocaleState(next);
  }, []);

  const value = useMemo<I18nValue>(
    () => ({
      locale,
      setLocale,
      t: (<Key extends MessageKey>(key: Key, ...rest: BoundRest<Key>) =>
        translate(locale, key, ...(rest as ParamsRest<Key>))) as BoundTranslate,
      format: {
        number: (count, language = locale) => formatNumber(count, language),
        dateTime: (at, language = locale) => formatDateTime(at, language),
        date: (at, language = locale) => formatDate(at, language),
        duration: (seconds, language = locale) => formatDuration(seconds, language),
      },
      describeError,
      describeCode,
    }),
    [locale, setLocale, describeError, describeCode],
  );

  return (
    <InternationalizationProvider locale={htmlLang(locale)} messages={{ 'zh-CN': zhCN }}>
      <I18nContext.Provider value={value}>{children}</I18nContext.Provider>
    </InternationalizationProvider>
  );
}

export function useI18n(): I18nValue {
  const value = useContext(I18nContext);
  if (value === null) throw new Error('useI18n must be used inside I18nProvider');
  return value;
}
