import { readFileSync } from 'node:fs'
import { expect, test } from '@playwright/test'

test('admin can run and revisit quality guardrail evaluations', async ({ page, baseURL }) => {
  if (baseURL !== 'http://localhost:15173') throw new Error('Use isolated QA')
  const accounts = JSON.parse(readFileSync('../.local/credentials.json', 'utf8')) as {
    tenant: string; email: string; password: string; roles: string[]
  }[]
  const admin = accounts.find(account => account.tenant === 'northstar' && account.roles.includes('admin'))!
  await page.goto('/login')
  await page.getByLabel('Workspace code').fill(admin.tenant)
  await page.getByLabel('Email address').fill(admin.email)
  await page.getByLabel('Password').fill(admin.password)
  await page.getByRole('button', { name: 'Sign in to workspace' }).click()
  await page.getByRole('link', { name: 'Evaluations', exact: true }).click()
  await page.getByRole('button', { name: 'Run evaluations' }).click()
  await expect(page.locator('.eval-summary')).toContainText('82 cases')
  await expect(page.locator('.eval-summary')).toContainText('Passed')
  await expect(page.locator('.eval-grid article').filter({ hasText: 'quality guardrails' })).toContainText('12 / 12')
  await page.reload()
  await expect(page.locator('.eval-summary')).toContainText('82 cases')
})
