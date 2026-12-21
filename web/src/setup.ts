import type { DomainProfile } from './api';

/** Edit explicit types without keeping relations or templates that depend on removed types. */
export function editTypes(profile: DomainProfile, value: string): DomainProfile {
  const entity_types: Record<string, string> = {};
  for (const line of value.split('\n').filter((line) => line.trim())) {
    const separator = line.indexOf(':');
    const name = (separator < 0 ? line : line.slice(0, separator)).trim();
    if (!/^[a-z][a-z0-9_-]{0,63}$/.test(name) || Object.hasOwn(entity_types, name))
      throw new Error('类型 ID 必须唯一，由小写字母、数字、下划线或连字符组成。');
    entity_types[name] = separator < 0 ? '' : line.slice(separator + 1).trim();
  }
  if (!Object.keys(entity_types).length) throw new Error('请至少保留一种知识类型。');
  const relations = Object.fromEntries(Object.entries(profile.relations).filter(([, value]) =>
    [...value.from, ...value.to].every((id) => Object.hasOwn(entity_types, id))));
  const templates = Object.fromEntries(Object.entries(profile.templates).filter(([id]) => Object.hasOwn(entity_types, id)));
  return { ...profile, entity_types, relations, templates };
}

export function typeText(profile: DomainProfile) {
  return Object.entries(profile.entity_types).map(([id, description]) => `${id}: ${description}`).join('\n');
}


export function relationText(profile: DomainProfile) {
  return Object.entries(profile.relations).map(([id, relation]) =>
    `${id}: ${relation.from.join(', ')} -> ${relation.to.join(', ')}`).join('\n');
}

export function editRelations(profile: DomainProfile, value: string): DomainProfile {
  const relations: DomainProfile['relations'] = {};
  for (const line of value.split('\n').filter((line) => line.trim())) {
    const matched = line.match(/^([a-z][a-z0-9_-]{0,63})\s*:\s*(.*?)\s*->\s*(.*?)$/);
    if (!matched || Object.hasOwn(relations, matched[1])) throw new Error('请使用唯一的关系 ID: 来源类型 -> 目标类型。');
    const from = matched[2].split(',').map((value) => value.trim());
    const to = matched[3].split(',').map((value) => value.trim());
    if (![...from, ...to].every((type) => Object.hasOwn(profile.entity_types, type)))
      throw new Error(`关系 ${matched[1]} 引用了未知类型。`);
    relations[matched[1]] = { from, to };
  }
  return { ...profile, relations };
}
