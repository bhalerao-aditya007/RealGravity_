import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import fs from 'node:fs';
import path from 'node:path';

const ROUTES = [
  { name: 'landing', query: '' },
  { name: 'office', query: 'view=office' },
  { name: 'swarm', query: 'view=swarm' },
  { name: 'settings', query: 'view=settings' },
];
const LANGS = ['en', 'te', 'hi'] as const;
const AXE_DIR = path.resolve(process.cwd(), '../docs/r5-evidence/axe');

test.describe('R5 Accessibility (axe-core: 0 serious/critical violations)', () => {
  test.beforeAll(() => {
    fs.mkdirSync(AXE_DIR, { recursive: true });
  });

  for (const lng of LANGS) {
    for (const route of ROUTES) {
      test(`${lng} ${route.name} has zero serious/critical axe violations`, async ({ page }) => {
        await page.addInitScript((langCode) => {
          localStorage.setItem('rg.lang', langCode);
          localStorage.setItem('rg.onboarding.done', '1');
        }, lng);

        const qs = [route.query, `lng=${lng}`].filter(Boolean).join('&');
        await page.goto(`/?${qs}`, { waitUntil: 'domcontentloaded' });
        await page.waitForTimeout(400);

        const results = await new AxeBuilder({ page })
          .exclude('canvas')
          .analyze();

        fs.writeFileSync(
          path.join(AXE_DIR, `${lng}-${route.name}.json`),
          JSON.stringify(results, null, 2),
        );

        const blocking = results.violations.filter(
          (v) => v.impact === 'serious' || v.impact === 'critical',
        );
        expect(
          blocking,
          `Axe violations on ${lng}/${route.name}: ${blocking.map((v) => `${v.id} (${v.impact}): ${v.help}`).join('; ')}`,
        ).toEqual([]);
      });
    }
  }
});
