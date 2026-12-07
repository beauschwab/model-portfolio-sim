import { test, expect } from '@playwright/test';

test('rate shock report runs the engine, shows limit status and exports', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto('/');
  await page.getByRole('button', { name: 'Open Rate Shocks', exact: true }).click();
  const panel = page.getByRole('region', { name: 'Rate Shocks', exact: true });
  const policy = panel.getByLabel('Rate shock policy', { exact: true });
  await expect(policy).toHaveValue(/"parallel_bp"/);
  // A limit on a scenario outside the set is refused by the engine and nothing is saved.
  const saved = JSON.parse(await policy.inputValue());
  await policy.fill(JSON.stringify({ ...saved, limits: [{ metric: 'eve', scenario: 'parallel_up_900', applicability: 'internal_limit', max_decline_pct: 5 }] }));
  await panel.getByRole('button', { name: 'Save policy', exact: true }).click();
  await expect(panel.getByRole('alert')).toContainText('outside the policy set');
  await policy.fill(JSON.stringify({ ...saved, parallel_bp: [200], limits: [
    { metric: 'eve', scenario: 'parallel_up_200', applicability: 'internal_limit', max_decline_pct: 0.01 },
    { metric: 'nii_12m', scenario: 'parallel_up_200', applicability: 'internal_limit', max_decline_pct: 99 }] }));
  await panel.getByRole('button', { name: 'Save policy', exact: true }).click();
  await expect(panel.getByText('Policy saved. Run the report again to apply it.', { exact: true })).toBeVisible();
  await panel.getByRole('button', { name: 'Run rate shocks', exact: true }).click();
  const table = panel.getByRole('table', { name: 'Rate shock report', exact: true });
  await expect(table).toBeVisible({ timeout: 55_000 });
  await expect(table.getByRole('row')).toHaveCount(10);   // two header rows and eight scenarios
  const up = table.getByRole('row').filter({ hasText: 'parallel up 200 bp' });
  await expect(up).toContainText('Breach −0.01%');
  await expect(up).toContainText('Within limit −99%');
  await expect(up).toContainText('No limit set');
  await expect(table.getByRole('row').filter({ hasText: 'ramp up 200 bp' })).toContainText('—');
  await expect(panel.getByText('Breach', { exact: true }).first()).toBeVisible();
  const download = page.waitForEvent('download');
  await panel.getByRole('button', { name: 'Export CSV', exact: true }).click();
  expect((await download).suggestedFilename()).toBe('rate-shocks.csv');
  await page.screenshot({ path: 'test-results/rate-shocks-desktop.png', fullPage: true });
  expect(errors).toEqual([]);
});

test('a saved capital treatment carries AFS marks into CET1 and can be removed', async ({ page }) => {
  test.setTimeout(150_000);   // the capital section revalues every position once more per scenario
  const errors: string[] = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto('/');
  await page.getByRole('button', { name: 'Open Rate Shocks', exact: true }).click();
  const panel = page.getByRole('region', { name: 'Rate Shocks', exact: true });
  const capital = panel.getByLabel('Capital policy', { exact: true });
  await expect(capital).toHaveValue(/"aoci-cet1-1"/);
  const example = JSON.parse(await capital.inputValue());
  const policy = { ...example.policy, identity: 'browser check', limit: { applicability: 'internal_limit', min_cet1_ratio_pct: 99 } };
  // A designation that matches no saved position is refused by the engine and nothing is saved.
  await capital.fill(JSON.stringify({ policy: { ...policy, designation: [{ book: 'mbs', id_prefix: 'NO-SUCH' }] }, capital: null }));
  await panel.getByRole('button', { name: 'Save capital treatment', exact: true }).click();
  await expect(panel.getByRole('alert')).toContainText('matches no position');
  await capital.fill(JSON.stringify({ policy, capital: { cet1: 200e9, rwa: 1300e9 } }));
  await panel.getByRole('button', { name: 'Save capital treatment', exact: true }).click();
  await expect(panel.getByText('Capital treatment saved. Run the report again to apply it.', { exact: true })).toBeVisible();
  await panel.getByRole('button', { name: 'Run rate shocks', exact: true }).click();
  const table = panel.getByRole('table', { name: 'AFS marks into CET1', exact: true });
  await expect(table).toBeVisible({ timeout: 110_000 });
  await expect(table.getByRole('columnheader', { name: 'CET1 ratio · full', exact: true })).toBeVisible();
  const base = table.getByRole('row').filter({ hasText: /^base/ });
  await expect(base).toContainText('15.38%');            // 200 / 1,300 with no opening excluded AOCI
  await expect(base).toContainText('+0 bp');
  const up = table.getByRole('row').filter({ hasText: 'parallel up 200 bp' });
  await expect(up).toContainText('Breach');              // every ratio is below a 99% floor
  await expect(up).toContainText('$-');                  // rates up lowers AFS fair value
  await expect(panel.getByText(/browser check · \d+ AFS positions/)).toBeVisible();
  await page.screenshot({ path: 'test-results/rate-shocks-capital-desktop.png', fullPage: true });
  await panel.getByRole('button', { name: 'Remove', exact: true }).click();
  await expect(panel.getByText('Capital treatment removed.', { exact: true })).toBeVisible();
  expect(errors).toEqual([]);
});
