import { test, expect } from '@playwright/test'
import { readFileSync } from 'node:fs'

test('configured live model answers through the workspace and records activity', async ({ page, baseURL }) => {
  test.skip(process.env.RUN_LIVE_MODEL_TESTS !== '1', 'Opt in to calls against configured providers')
  const accounts = JSON.parse(readFileSync('../.local/credentials.json', 'utf8'))
  const account = accounts.find((item: { roles: string[]; tenant: string }) =>
    item.roles.includes('admin') && item.tenant === 'northstar')
  if (baseURL !== 'http://localhost:15173') throw new Error('Use isolated QA')
  await page.goto('/login')
  await page.getByLabel('Workspace code').fill(account.tenant)
  await page.getByLabel('Email address').fill(account.email)
  await page.getByLabel('Password').fill(account.password)
  await page.getByRole('button', { name: 'Sign in to workspace' }).click()
  await expect(page).toHaveURL(/workspace$/)
  const config = await (await page.request.get('/api/models/config')).json()
  expect(config.hosted_enabled).toBe(true)
  expect(config.routes.length).toBeGreaterThan(0)
  await page.getByLabel('Question').fill('How many days does Northstar allow for refunds?')
  const stream = page.waitForResponse(r => r.url().endsWith('/knowledge/query/stream'))
  await page.getByRole('button', { name: /Find answer/ }).click()
  const response = await stream
  expect(response.status()).toBe(200)
  const events = (await response.text()).trim().split('\n').map(line => JSON.parse(line))
  expect(events.some(event => event.type === 'error')).toBe(false)
  const answer = events.find(event => event.type === 'answer').answer
  expect(answer.mode).toBe('gateway')
  expect(answer.answer).toContain('14 days')
  expect(Object.keys(answer.sources).length).toBeGreaterThan(0)
  await expect(page.locator('.answer-text')).toContainText('14 days')
  await page.getByRole('link', { name: 'Models' }).click()
  await expect(page.getByText('Hosted model routing configured')).toBeVisible()
  await expect(page.getByText(config.routes[0], { exact: true }).first()).toBeVisible()
  await page.screenshot({ path: '../.local/browser-proof/openrouter-live.png', fullPage: true })
  await page.getByRole('button', { name: 'Sign out' }).click()
})
