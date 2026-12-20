import { test, expect } from '@playwright/test';

test.describe('R5 Language Switcher & Translation Rendering', () => {
  test('switches en -> te -> hi cleanly without reload and persists html[lang]', async ({ page }) => {
    await page.addInitScript(() => {
      if (!localStorage.getItem('rg.onboarding.done')) localStorage.setItem('rg.onboarding.done', '1');
      if (!localStorage.getItem('rg.lang')) localStorage.setItem('rg.lang', 'en');
    });

    await page.goto('/', { waitUntil: 'domcontentloaded' });
    await expect(page.locator('html')).toHaveAttribute('lang', 'en');

    // Type a task goal and confirm switching language does NOT clear user input
    const input = page.locator('#task-input');
    await input.fill('Build a student notes app');

    // Switch to Telugu
    await page.getByRole('radio', { name: 'తెలుగు' }).click();
    await expect(page.locator('html')).toHaveAttribute('lang', 'te');
    await expect(input).toHaveValue('Build a student notes app');
    await expect(page.locator('body')).toContainText('ఆఫీస్');

    // Switch to Hindi
    await page.getByRole('radio', { name: 'हिन्दी' }).click();
    await expect(page.locator('html')).toHaveAttribute('lang', 'hi');
    await expect(input).toHaveValue('Build a student notes app');
    await expect(page.locator('body')).toContainText('ऑफिस');

    // Reload and verify Hindi persists from localStorage
    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(page.locator('html')).toHaveAttribute('lang', 'hi');
  });
});
