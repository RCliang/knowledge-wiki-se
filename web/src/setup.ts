import { currentLocale, translate, type Locale } from './i18n/core';
import type { DomainProfile, ProfileDisplay } from './api';

/** Edit explicit types without keeping relations or templates that depend on removed types.
 *
 * `shown` is what the reader was shown of the saved types, in the language on show. A line left as
 * it was shown keeps its saved description: what the service offers as a translation is not what
 * the reader wrote, and only what the reader wrote is written back. */
export function editTypes(profile: DomainProfile, value: string, locale: Locale = currentLocale(),
                           shown?: ProfileDisplay): DomainProfile {
  const entity_types: Record<string, string> = {};
  for (const line of value.split('\n').filter((line) => line.trim())) {
    const separator = line.indexOf(':');
    const name = (separator < 0 ? line : line.slice(0, separator)).trim();
    if (!/^[a-z][a-z0-9_-]{0,63}$/.test(name) || Object.hasOwn(entity_types, name))
      throw new Error(translate(locale, 'setup.edit.typeIdInvalid'));
    entity_types[name] = separator < 0 ? '' : line.slice(separator + 1).trim();
  }
  for (const [name, description] of Object.entries(entity_types)) {
    if (shown?.entity_types[name] === description && profile.entity_types[name] !== undefined) {
      entity_types[name] = profile.entity_types[name];
    }
  }
  if (!Object.keys(entity_types).length) throw new Error(translate(locale, 'setup.edit.typesEmpty'));
  const relations = Object.fromEntries(Object.entries(profile.relations).filter(([, value]) =>
    [...value.from, ...value.to].every((id) => Object.hasOwn(entity_types, id))));
  const templates = Object.fromEntries(Object.entries(profile.templates).filter(([id]) => Object.hasOwn(entity_types, id)));
  return { ...profile, entity_types, relations, templates };
}

export function typeText(profile: DomainProfile) {
  return Object.entries(profile.entity_types).map(([id, description]) => `${id}: ${description}`).join('\n');
}

/** The type text the reader is shown: one `id: description` line per saved type, with the saved
 * description replaced by the one in the language on show whenever the service offers it. What is
 * saved stays as it is; only what is displayed follows the language. */
export function shownTypeText(profile: DomainProfile, display?: ProfileDisplay): string {
  const shown = display ?? profile.display;
  return Object.entries(profile.entity_types)
    .map(([id, description]) => `${id}: ${shown?.entity_types[id] ?? description}`)
    .join('\n');
}

export function relationText(profile: DomainProfile) {
  return Object.entries(profile.relations).map(([id, relation]) =>
    `${id}: ${relation.from.join(', ')} -> ${relation.to.join(', ')}`).join('\n');
}

export function editRelations(profile: DomainProfile, value: string, locale: Locale = currentLocale()): DomainProfile {
  const relations: DomainProfile['relations'] = {};
  for (const line of value.split('\n').filter((line) => line.trim())) {
    const matched = line.match(/^([a-z][a-z0-9_-]{0,63})\s*:\s*(.*?)\s*->\s*(.*?)$/);
    if (!matched || Object.hasOwn(relations, matched[1])) throw new Error(translate(locale, 'setup.edit.relationInvalid'));
    const from = matched[2].split(',').map((value) => value.trim());
    const to = matched[3].split(',').map((value) => value.trim());
    if (![...from, ...to].every((type) => Object.hasOwn(profile.entity_types, type)))
      throw new Error(translate(locale, 'setup.edit.relationUnknownType', { id: matched[1] }));
    relations[matched[1]] = { from, to };
  }
  return { ...profile, relations };
}
