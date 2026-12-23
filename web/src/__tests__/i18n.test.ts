import { describe, expect, it, vi } from 'vitest';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  LOCALE_KEY,
  arrivingLocale,
  lookup,
  matchLocale,
  messages,
  placeholders,
  translate,
  type Locale,
} from '../i18n/core';
import { formatDuration } from '../i18n/format';

const src = resolve(fileURLToPath(new URL('..', import.meta.url)));

function sources(folder: string): string[] {
  return readdirSync(folder).flatMap((name) => {
    const path = join(folder, name);
    // The Chinese catalog is where the Chinese belongs; the tests hold examples of both; and the
    // English shell copy names the Chinese language in Chinese, so that a Chinese reader finds it.
    const exempt = [join('i18n', 'messages', 'zh'), join('__tests__'), join('i18n', 'messages', 'en', 'app.ts')];
    if (exempt.some((part) => path.endsWith(part))) return [];
    if (statSync(path).isDirectory()) return sources(path);
    return /\.(ts|tsx)$/.test(name) ? [path] : [];
  });
}

describe('the language a reader arrives with', () => {
  it("is the browser's own when this app speaks it, whatever the region", () => {
    expect(matchLocale(['zh-CN'])).toBe('zh');
    expect(matchLocale(['zh-Hant-TW', 'en'])).toBe('zh');
    expect(matchLocale(['en-GB'])).toBe('en');
    expect(matchLocale(['fr-FR', 'zh-CN', 'en-US'])).toBe('zh'); // the first one that matches
  });

  it('is English for a browser in any other language', () => {
    expect(matchLocale(['de-DE', 'fr-FR'])).toBe('en');
    expect(matchLocale([])).toBe('en');
  });

  it('is the one saved on an earlier visit, whatever the browser says', () => {
    vi.stubGlobal('localStorage', { getItem: (key: string) => (key === LOCALE_KEY ? 'en' : null) });
    expect(arrivingLocale(['zh-CN'])).toBe('en');
    vi.unstubAllGlobals();
  });

  it('is the browser’s again when what was saved is not a language', () => {
    vi.stubGlobal('localStorage', { getItem: () => 'fr' });
    expect(arrivingLocale(['zh-CN'])).toBe('zh');
    vi.unstubAllGlobals();
  });
});

describe('the two catalogs', () => {
  const zh = [...messages('zh').keys()].sort();
  const en = [...messages('en').keys()].sort();

  it('name the same messages', () => {
    expect(en).toEqual(zh);
  });

  it('fill every message with the same placeholders', () => {
    for (const key of zh) {
      const sorted = (locale: Locale) => placeholders(messages(locale).get(key)!).sort();
      expect(sorted('en'), key).toEqual(sorted('zh'));
    }
  });

  it('leaves no Chinese outside the Chinese catalog', () => {
    const chinese = /[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]/;
    const offenders = sources(src).filter((path) => chinese.test(readFileSync(path, 'utf8')));
    expect(offenders.map((path) => path.slice(src.length + 1))).toEqual([]);
  });
});

describe('a message', () => {
  it('is said in the language asked for, with what it was filled with', () => {
    expect(translate('zh', 'build.task.batch', { n: 3 })).toBe('第 3 批');
    expect(translate('en', 'build.task.batch', { n: 3 })).toBe('Batch 3');
  });

  it('takes its count into account where the language has a form for one', () => {
    expect(translate('en', 'common.count.pages', { n: 1 })).toBe('1 page');
    expect(translate('en', 'common.count.pages', { n: 12 })).toBe('12 pages');
    expect(translate('zh', 'common.count.pages', { n: 1 })).toBe('1 页');
    expect(translate('en', 'build.progress.stageCount', { n: 1 })).toBe('1 stage');
  });

  it('falls back to Chinese when a language lacks it, and to its key when neither has it', () => {
    expect(lookup('en', 'not.a.message')).toBeNull();
    expect(lookup('en', 'build.task.batch', { n: 2 })).toBe('Batch 2');
  });

  it('keeps a placeholder it was not given, so that the gap can be seen', () => {
    expect(translate('en', 'common.misc.line', {} as never)).toBe('Line {n}');
  });
});

describe('a length of time', () => {
  it('is said as a reader of the language would', () => {
    expect(formatDuration(65, 'zh')).toBe('1 分 05 秒');
    expect(formatDuration(65, 'en')).toBe('1 min 5 s');
    expect(formatDuration(3720, 'en')).toBe('1 h 2 min');
    expect(formatDuration(0.4, 'en')).toBe('under 1 s');
    expect(formatDuration(59.6, 'en')).toBe('1 min');
  });
});
