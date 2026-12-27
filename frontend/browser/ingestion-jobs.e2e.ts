import { randomUUID } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { expect, test } from '@playwright/test'

test('indexes a document in the background and removes it from search', async ({ page, baseURL }) => {
  if (baseURL !== 'http://localhost:15173') throw new Error('Use isolated QA')
  const accounts = JSON.parse(readFileSync('../.local/credentials.json', 'utf8')) as {
    tenant: string; email: string; password: string; roles: string[]
  }[]
  const admin = accounts.find(item => item.tenant === 'northstar' && item.roles.includes('admin'))
  if (!admin) throw new Error('Seed QA first')
  const key = `qa-${randomUUID()}`
  await page.goto('/login')
  await page.getByLabel('Workspace code').fill(admin.tenant)
  await page.getByLabel('Email address').fill(admin.email)
  await page.getByLabel('Password').fill(admin.password)
  await page.getByRole('button', { name: 'Sign in to workspace' }).click()
  await expect(page).toHaveURL(/workspace$/)
  const ingestion = page.locator('#knowledge details.ingestion')
  await ingestion.locator('summary').click()
  await ingestion.getByLabel('Document key').fill(key)
  await ingestion.getByLabel('Title').fill('QA orchard dispatch')
  await ingestion.getByLabel('Entire workspace').check()
  await ingestion.getByLabel('Document text').fill('The orchard dispatch desk opens at noon every Saturday.')
  await ingestion.getByRole('button', { name: 'Index document' }).click()
  await expect(ingestion.locator('.approval-card').filter({ hasText: key })).toContainText('indexed', { timeout: 60000 })
  await page.getByRole('link', { name: 'Administration' }).click()
  const panel = page.getByRole('region', { name: 'Workspace administration' })
  await panel.getByRole('button', { name: 'Document access' }).click()
  const doc = panel.locator('details').filter({ hasText: 'QA orchard dispatch' })
  await doc.locator('summary').click()
  page.once('dialog', dialog => dialog.accept())
  await doc.getByRole('button', { name: 'Remove document' }).click()
  await expect(doc).toHaveCount(0)
  const response = await page.request.post('/api/knowledge/query', {
    headers: { Origin: baseURL }, data: { question: 'When does the orchard dispatch desk open?' },
  })
  expect(response.ok()).toBeTruthy()
  const data = await response.json()
  expect(JSON.stringify(data.sources)).not.toContain('QA orchard dispatch')
})
