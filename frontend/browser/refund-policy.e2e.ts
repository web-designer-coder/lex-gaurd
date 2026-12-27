import { readFileSync } from 'node:fs'
import { expect, test } from '@playwright/test'

test('policy publishing changes workspace routing and preserves history', async ({ page, baseURL }) => {
  if (baseURL !== 'http://localhost:15173') throw new Error('Use isolated QA')
  const accounts = JSON.parse(readFileSync('../.local/credentials.json', 'utf8')) as {
    tenant: string; email: string; password: string; roles: string[]
  }[]
  const admin = accounts.find(a => a.tenant === 'northstar' && a.roles.includes('admin'))
  if (!admin) throw new Error('Seed the Northstar administrator in QA')
  await page.goto('/login')
  await page.getByLabel('Workspace code').fill(admin.tenant)
  await page.getByLabel('Email address').fill(admin.email)
  await page.getByLabel('Password').fill(admin.password)
  await page.getByRole('button', { name: 'Sign in to workspace' }).click()
  await expect(page).toHaveURL(/workspace$/)
  await page.getByRole('link', { name: 'Refund policy' }).click()
  const policy = page.locator('#refund-policy')
  await expect(policy).toContainText('Version 1')
  await policy.getByLabel('Automatic draft limit (₹)').fill('1500.25')
  await policy.getByLabel('Reason for change').fill('Policy verification')
  await policy.getByRole('button', { name: 'Publish policy version' }).click()
  await expect(policy.getByRole('status')).toContainText('Version 2 is active')
  await expect(policy).toContainText('₹1,500.25')
  await policy.getByRole('button', { name: 'Use version 1 rule' }).click()
  await policy.getByRole('button', { name: 'Publish policy version' }).click()
  await expect(policy.getByRole('status')).toContainText('Version 3 is active')
  await page.reload()
  await page.getByRole('link', { name: 'Refund policy' }).click()
  await expect(policy).toContainText('Version 3 · Active')
  await expect(policy).toContainText('Policy verification')
})
