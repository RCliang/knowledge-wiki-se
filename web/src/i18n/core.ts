/** The language the workbench is shown in, and the copy itself.
 *
 * Each reader picks a language and the browser keeps it; a first visit takes the first of the
 * browser's languages this app speaks, and English when there is none. The copy lives in
 * messages/zh and messages/en, one file per feature, with the same keys and the same `{placeholders}`
 * on both sides. Chinese is the shape every other language is checked against at compile time. */

import { zh } from './messages/zh';
import { en } from './messages/en';

export type Locale = 'zh' | 'en';

export const LOCALES: readonly Locale[] = ['zh', 'en'];

/** Where the reader's choice is kept. */
export const LOCALE_KEY = 'kwiki.locale';

/** What an English browser falls back to, and the language of any copy not yet translated. */
export const DEFAULT_LOCALE: Locale = 'en';

/** The tag for `html.lang`, `Intl` and the design system's own component strings. */
export const htmlLang = (locale: Locale): string => (locale === 'zh' ? 'zh-CN' : 'en');

export function isLocale(value: unknown): value is Locale {
  return value === 'zh' || value === 'en';
}

/** One form for a count of one and another for every other count. Chinese never needs it, but may
 * use it, so that the two catalogs keep the same shape. */
export interface Plural {
  readonly one: string;
  readonly other: string;
}

export type Message = string | Plural;
export type Tree = { readonly [key: string]: Message | Tree };

/** The shape a translation of `T` must have: the same keys, each leaf a message. */
export type TranslationOf<T> = {
  readonly [K in keyof T]: T[K] extends string | Plural ? Message : TranslationOf<T[K]>;
};

export const catalogs: Record<Locale, Tree> = { zh, en };

// --- keys -----------------------------------------------------------------------------------------

type Paths<T> = {
  [K in keyof T & string]: T[K] extends string | Plural ? K : `${K}.${Paths<T[K]>}`;
}[keyof T & string];

type Leaf<T, Key extends string> = Key extends `${infer Head}.${infer Rest}`
  ? Leaf<T[Head & keyof T], Rest>
  : T[Key & keyof T];

/** Every message, named by its path from the root of the Chinese catalog. */
export type MessageKey = Paths<typeof zh>;
export type MessageOf<Key extends MessageKey> = Leaf<typeof zh, Key>;

type Arguments<Text extends string> = Text extends `${string}{${infer Name}}${infer Rest}`
  ? Name | Arguments<Rest>
  : never;

/** The words of a message that its placeholders are filled with; a message in two forms asks for
 * the same ones in both. */
type WordsOf<M> = (M extends string ? M : M extends Plural ? M['other'] : string) & string;

/** The `{placeholders}` a message is filled with. */
type WordsOfKey<Key extends MessageKey> = WordsOf<MessageOf<Key>>;

export type ParamsOf<Key extends MessageKey> = [Arguments<WordsOfKey<Key>>] extends [never]
  ? Record<never, never>
  : Record<Arguments<WordsOfKey<Key>>, string | number>;

/** What a call passes after the key: the placeholders when there are any, nothing when there are not. */
export type ParamsRest<Key extends MessageKey> = [ParamsOf<Key>] extends [Record<never, never>]
  ? [params?: Record<never, never>]
  : [params: ParamsOf<Key>];

// --- the language in use --------------------------------------------------------------------------

function storedLocale(): Locale | null {
  try {
    const value = typeof localStorage === 'undefined' ? null : localStorage.getItem(LOCALE_KEY);
    return isLocale(value) ? value : null;
  } catch {
    return null; // storage the browser will not give out
  }
}

/** The language a reader arrives with: the one saved on an earlier visit, else the first of the
 * browser's languages this app speaks, else English. */
export function arrivingLocale(languages: Iterable<string> = []): Locale {
  return storedLocale() ?? matchLocale(languages);
}

/** The first of `languages` this app speaks: Chinese for any Chinese, English for any English. */
export function matchLocale(languages: Iterable<string>): Locale {
  for (const tag of languages) {
    const language = tag.toLowerCase().split('-')[0];
    if (isLocale(language)) return language;
  }
  return DEFAULT_LOCALE;
}

// Set as the provider mounts and whenever the reader switches, so that the helpers outside React
// (build.ts, integrations.ts) name things in the language on show.
let active: Locale =
  typeof navigator === 'undefined' ? DEFAULT_LOCALE : arrivingLocale(navigator.languages ?? []);

export function currentLocale(): Locale {
  return active;
}

export function activateLocale(locale: Locale): void {
  active = locale;
}

// --- looking a message up -------------------------------------------------------------------------

const flat = new Map<Locale, Map<string, Message>>();

function isPlural(value: Message | Tree): value is Plural {
  return typeof (value as Plural).one === 'string' && typeof (value as Plural).other === 'string';
}

function flattened(tree: Tree, prefix = ''): Map<string, Message> {
  const entries = new Map<string, Message>();
  for (const [key, value] of Object.entries(tree)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === 'string' || isPlural(value)) entries.set(path, value);
    else for (const [inner, message] of flattened(value, path)) entries.set(inner, message);
  }
  return entries;
}

function messagesOf(locale: Locale): Map<string, Message> {
  let messages = flat.get(locale);
  if (!messages) flat.set(locale, (messages = flattened(catalogs[locale])));
  return messages;
}

/** Every message of a language by its key, flat: what the tests compare between languages. */
export function messages(locale: Locale): ReadonlyMap<string, Message> {
  return messagesOf(locale);
}

const PLACEHOLDER = /\{(\w+)\}/g;

/** The `{names}` a message asks for. */
export function placeholders(message: Message): string[] {
  const forms = typeof message === 'string' ? [message] : [message.one, message.other];
  return [...new Set(forms.flatMap((form) => [...form.matchAll(PLACEHOLDER)].map((match) => match[1])))];
}

function interpolate(text: string, params: Record<string, string | number>): string {
  return text.replace(PLACEHOLDER, (whole, name: string) => (name in params ? String(params[name]) : whole));
}

function form(locale: Locale, count: unknown, plural: Plural): string {
  // English is the only language here with a form of its own for one; the count is always `n`.
  if (locale !== DEFAULT_LOCALE || count === undefined) return plural.other;
  return Number(count) === 1 ? plural.one : plural.other;
}

/** A message by a key known only as the page runs, an error code the service sends: filled in, or
 * null when there is no such message. A message the language lacks comes from Chinese. */
export function lookup(locale: Locale, key: string, params: Record<string, string | number> = {}): string | null {
  const message = messagesOf(locale).get(key) ?? messagesOf('zh').get(key);
  if (message === undefined) return null;
  return interpolate(typeof message === 'string' ? message : form(locale, params.n, message), params);
}

/** A message in a language, filled in. A message the language lacks comes from Chinese; a key that
 * is in neither is shown as itself, so that it is never silently blank. */
export function translate<Key extends MessageKey>(
  locale: Locale,
  key: Key,
  ...rest: ParamsRest<Key>
): string {
  const params = (rest[0] ?? {}) as Record<string, string | number>;
  return lookup(locale, key, params) ?? key;
}

export type Translate = <Key extends MessageKey>(locale: Locale, key: Key, ...rest: ParamsRest<Key>) => string;

/** The same, bound to one language: what the helpers outside React keep. */
export function translator(locale: Locale) {
  return <Key extends MessageKey>(key: Key, ...rest: ParamsRest<Key>) => translate(locale, key, ...rest);
}

/** The name in each language of a thing the service names by a key. */
export function named<K extends string>(locale: Locale, names: Record<Locale, Record<K, string>>, key: K): string {
  return names[locale][key];
}
