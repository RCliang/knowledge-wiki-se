/** The shell of the app: the page title, the side navigation, the language switch. */
import type { TranslationOf } from '../../core';
import type { app as zhApp } from '../zh/app';

export const app: TranslationOf<typeof zhApp> = {
  title: 'knowledge-wiki-se · A knowledge wiki you can trace',
  brand: 'knowledge-wiki',
  subheading: 'Self-hosted knowledge base',
  nav: {
    sectionKnowledge: 'Knowledge',
    sectionEvolution: 'Updates & versions',
    sectionSystem: 'System',
    overview: 'Knowledge space',
    setup: 'Create knowledge base',
    structure: 'Domain & structure',
    demo: 'Sample wiki',
    wiki: 'Wiki & graph',
    query: 'Ask with sources',
    conflicts: 'Conflicts & risks',
    runs: 'Documents & builds',
    history: 'Version history & diff',
    settings: 'Settings & prompts',
  },
  language: {
    label: 'Interface language',
    zh: '简体中文',
    en: 'English',
    switchTo: 'Switch to {language}',
  },
  missingPage: '“{path}” is not in the knowledge base; opened {opened} instead',
};
