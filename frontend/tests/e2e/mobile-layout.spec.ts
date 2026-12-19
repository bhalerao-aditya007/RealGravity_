import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const ROUTES = [
  { name: 'landing', query: '' },
  { name: 'office', query: 'view=office' },
  { name: 'swarm', query: 'view=swarm' },
  { name: 'settings', query: 'view=settings' },
];

const LANGS = ['en', 'te', 'hi'] as const;
const VIEWPORTS = [
  { width: 360, height: 640, tag: '360x640' },
  { width: 320, height: 568, tag: '320x568' },
];

const EVIDENCE_DIR = path.resolve(process.cwd(), '../docs/r5-evidence/mobile');

test.describe('R5 Mobile Layout (no horizontal overflow)', () => {
  test.beforeAll(() => {
    fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
  });

  for (const vp of VIEWPORTS) {
    for (const lng of LANGS) {
      for (const route of ROUTES) {
        test(`${vp.tag} ${lng} ${route.name} has no horizontal overflow`, async ({ browser }) => {
          const context = await browser.newContext({
            viewport: { width: vp.width, height: vp.height },
            isMobile: true,
            hasTouch: true,
          });
          const page = await context.newPage();

          await page.addInitScript((langCode) => {
            localStorage.setItem('rg.lang', langCode);
            localStorage.setItem('rg.onboarding.done', '1');
          }, lng);

          const qs = [route.query, `lng=${lng}`].filter(Boolean).join('&');
          await page.goto(`/?${qs}`, { waitUntil: 'domcontentloaded' });
          await page.waitForTimeout(400);

          const metrics = await page.evaluate(() => {
            const innerW = window.innerWidth;
            const scrollW = document.documentElement.scrollWidth;
            const offenders: string[] = [];
            for (const el of Array.from(document.querySelectorAll('*'))) {
              if (el.closest('pre, [data-scroll-container], canvas')) continue;
              const style = window.getComputedStyle(el);
              if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') continue;
              const rect = el.getBoundingClientRect();
              if (rect.width === 0 || rect.height === 0) continue;
              if (rect.right > innerW + 2) {
                offenders.push(`${el.tagName.toLowerCase()}.${String(el.className).slice(0, 40)} right=${Math.round(rect.right)}>${innerW}`);
                if (offenders.length >= 5) break;
              }
            }
            return { innerW, scrollW, offenders };
          });

          if (vp.width === 360) {
            await page.screenshot({
              path: path.join(EVIDENCE_DIR, `${lng}-${route.name}.png`),
              fullPage: false,
            });
          }

          expect(metrics.scrollW, `scrollWidth ${metrics.scrollW} > innerWidth ${metrics.innerW}`).toBeLessThanOrEqual(metrics.innerW + 1);
          expect(metrics.offenders, `Overflowing elements: ${metrics.offenders.join('; ')}`).toEqual([]);
          await context.close();
        });
      }
    }
  }
});
