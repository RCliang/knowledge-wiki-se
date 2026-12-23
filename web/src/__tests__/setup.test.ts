import { describe, expect, it } from 'vitest';
import { editRelations, editTypes, relationText, shownTypeText, typeText } from '../setup';
import { parseRoute, formatRoute } from '../route';
import type { DomainProfile } from '../api';

const profile: DomainProfile = {
  id: 'personal', version: 1, schema_version: 1, title: 'Reading', domain_context: '',
  entity_types: { work: '作品', person: '作者' },
  relations: { by: { from: ['work'], to: ['person'] } },
  rules: [], templates: {}, examples: [],
};
describe('setup', () => {
  it('keeps IDs and clears references to removed types', () => {
    expect(typeText(profile)).toBe('work: 作品\nperson: 作者');
    expect(editTypes(profile, 'work: 新作品').relations).toEqual({});
    expect(() => editTypes(profile, 'work\nwork')).toThrow();
    expect(() => editTypes(profile, '')).toThrow();
  });
  it('writes back only the lines the reader wrote, not what the language on show made of the rest', () => {
    const shown = { title: 'Reading', entity_types: { work: 'Work', person: 'Author' }, examples: [] };
    expect(shownTypeText(profile, shown)).toBe('work: Work\nperson: Author');
    // One line added to the text as shown in English: the two shown lines are not the reader's words.
    const edited = editTypes(profile, 'work: Work\nperson: Author\nplace: Reading room', 'en', shown);
    expect(edited.entity_types).toEqual({ work: '作品', person: '作者', place: 'Reading room' });
    expect(edited.relations).toEqual(profile.relations);
    // A line the reader changed is saved as written.
    expect(editTypes(profile, 'work: Works read this year\nperson: Author', 'en', shown).entity_types.work).toBe('Works read this year');
    // Without a translation on show there is nothing to tell apart: the text is the reader's.
    expect(editTypes(profile, 'work: Work\nperson: Author', 'en').entity_types).toEqual({ work: 'Work', person: 'Author' });
  });
  it('validates relation endpoints and supports deleting a recommendation', () => {
    expect(relationText(profile)).toBe('by: work -> person');
    expect(editRelations(profile, '').relations).toEqual({});
    expect(editRelations(profile, 'created: person -> work').relations.created).toEqual({ from: ['person'], to: ['work'] });
    expect(() => editRelations(profile, 'created: unknown -> work')).toThrow();
  });
  it('opens overview and preserves complete knowledge links', () => {
    expect(parseRoute('#/entity/book')).toEqual({ tab: 'wiki', param: 'entities/book.md' });
    expect(formatRoute({ tab: 'overview' })).toBe('#/overview');
    expect(parseRoute('#/setup')).toEqual({ tab: 'setup' });
    expect(parseRoute('#/demo/entities/order-service.md')).toEqual({ tab: 'demo', param: 'entities/order-service.md' });
  });
});
