// Unit and component tests (Vitest + Testing Library), in a browser-like document. End-to-end tests are Playwright's.

import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
    setupFiles: ['src/test-setup.ts'],
    // a stylesheet read as text (?raw: the type-ramp check) keeps its words; every other stylesheet is left out
    css: { include: [/\.css\?raw$/], modules: { classNameStrategy: 'non-scoped' } },
  },
});
