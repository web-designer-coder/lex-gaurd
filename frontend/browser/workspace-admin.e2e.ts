import { randomUUID } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { expect, test, type Page } from '@playwright/test'

test.use({ screenshot: 'off', trace: 'off' })

async function signIn(page: Page, tenant: string, email: string, password: string) {
  await page.goto('/login')
  await page.getByLabel('Workspace code').fill(tenant)
  await page.getByLabel('Email address').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in to workspace' }).click()
  await expect(page).toHaveURL(/\/workspace$/)
}

test('administrator invites a member and controls reviewer and document access', async ({ page, browser, baseURL }) => {
  if (baseURL !== 'http://localhost:15173') throw new Error('Use the isolated QA workspace')
  const accounts = JSON.parse(readFileSync('../.local/credentials.json', 'utf8')) as {
    tenant: string; email: string; password: string; roles: string[]
  }[]
  const admin = accounts.find(account => account.tenant === 'northstar' && account.roles.includes('admin'))
  if (!admin) throw new Error('Seed the Northstar administrator in QA')
  const email = `qa-${randomUUID()}@example.test`
  const password = randomUUID()
  const invited = await browser.newContext({ baseURL, reducedMotion: 'reduce' })
  try {
    const member = await invited.newPage()
    await signIn(page, admin.tenant, admin.email, admin.password)
    await page.getByRole('link', { name: 'Administration' }).click()
    const panel = page.getByRole('region', { name: 'Workspace administration' })
    const invite = panel.locator('details').filter({ hasText: 'Invite a member' })
    await invite.locator('summary').click()
    await invite.getByLabel('Email address').fill(email)
    await invite.getByLabel('Support agent').check()
    await invite.getByRole('button', { name: 'Create invitation link' }).click()
    await expect(invite.getByLabel('One-time invitation link')).toBeVisible()
    const link = await invite.getByLabel('One-time invitation link').inputValue()
    await member.goto(link)
    await member.getByLabel('Display name').fill('Order 3 QA reviewer')
    await member.getByLabel('Choose a password').fill(password)
    await member.getByRole('button', { name: 'Accept invitation' }).click()
    await expect(member.getByRole('heading', { name: 'Your account is ready' })).toBeVisible()
    await signIn(member, admin.tenant, email, password)
    await expect(member.getByRole('link', { name: 'Administration' })).toHaveCount(0)
    expect((await (await member.request.get('/api/approvals')).json()).can_review).toBe(false)

    const answer = await member.request.post('/api/knowledge/query', {
      headers: { Origin: baseURL }, data: { question: 'How many days does Northstar allow for refunds?' },
    })
    expect(answer.ok()).toBeTruthy()
    const knowledge = await answer.json()
    expect(knowledge.status).toBe('answered')
    const source = Object.values(knowledge.sources as Record<string, { chunk_id: string }>)[0]
    expect(source?.chunk_id).toBeTruthy()
    const citation = `/api/knowledge/sources/${source.chunk_id}`
    expect((await member.request.get(citation)).status()).toBe(200)

    await panel.getByRole('button', { name: 'Refresh members and invitations' }).click()
    const memberCard = panel.locator('details').filter({ hasText: email })
    await memberCard.locator('summary').click()
    await memberCard.getByLabel('Billing lead').check()
    await memberCard.getByRole('button', { name: 'Save member access' }).click()
    await expect(memberCard.getByRole('status')).toHaveText('Member access saved.')
    expect((await (await member.request.get('/api/approvals')).json()).can_review).toBe(true)

    await panel.getByRole('button', { name: 'Document access' }).click()
    const doc = panel.locator('details').filter({ hasText: 'Northstar refund policy' })
    await doc.locator('summary').click()
    await doc.getByLabel('Everyone in this workspace').uncheck()
    await doc.getByLabel('Allowed role IDs').fill('admin')
    await doc.getByRole('button', { name: 'Save document access' }).click()
    await expect(doc.getByRole('status')).toHaveText('Document access saved.')
    try {
      expect((await member.request.get(citation)).status()).toBe(404)
      expect((await page.request.get(citation)).status()).toBe(200)
    } finally {
      await doc.getByLabel('Everyone in this workspace').check()
      const published = page.waitForResponse(response =>
        response.url().endsWith('/access') && response.request().method() === 'POST',
      )
      await doc.getByRole('button', { name: 'Save document access' }).click()
      expect((await published).status()).toBe(200)
    }
  } finally {
    await invited.close()
  }
})
