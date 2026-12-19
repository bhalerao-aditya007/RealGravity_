import { test, expect } from '@playwright/test';

test.describe('R5 Onboarding Tour (<= 5 steps, replayable, keyboard accessible)', () => {
  test('shows on first run, completes 5 steps, persists done, and replays from Help / ?tour=1', async ({ page }) => {
    await page.addInitScript(() => {
      localStorage.removeItem('rg.onboarding.done');
      localStorage.setItem('rg.lang', 'en');
    });

    await page.goto('/', { waitUntil: 'domcontentloaded' });
    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText('Step 1 of 5');

    // Step through all 5 steps via Next button
    for (let s = 2; s <= 5; s++) {
      await dialog.getByRole('button', { name: 'Next' }).click();
      await expect(dialog).toContainText(`Step ${s} of 5`);
    }

    // Complete tour on step 5
    await dialog.getByRole('button', { name: 'Start my first task' }).click();
    await expect(dialog).toBeHidden();

    // Reload — should NOT re-open automatically
    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('dialog')).toBeHidden();

    // Replay from Help / Replay tour button
    await page.getByRole('button', { name: 'Replay tour' }).click();
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText('Step 1 of 5');

    // Escape opens skip confirmation when not on final step
    await page.keyboard.press('Escape');
    await expect(page.getByRole('alertdialog')).toBeVisible();
    await page.getByRole('alertdialog').getByRole('button', { name: 'Stay' }).click();
    await expect(dialog).toBeVisible();

    // URL deep-link ?tour=1 opens tour
    await page.goto('/?tour=1', { waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('dialog')).toBeVisible();
    await expect(page.getByRole('dialog')).toContainText('Step 1 of 5');
  });
});
