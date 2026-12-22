import { beforeEach } from 'vitest';
import { activateLocale } from './src/i18n/core';

// The helpers outside React name things in the language on show. Outside a browser there is none,
// so every test says which one it means before it starts; Chinese is what the existing
// expectations are written in.
beforeEach(() => activateLocale('zh'));
