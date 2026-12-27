import { test, expect, type Page } from '@playwright/test'
import { readFileSync, writeFileSync } from 'node:fs'
import { randomUUID } from 'node:crypto'

const accounts = JSON.parse(readFileSync('../.local/credentials.json', 'utf8'))
const button = (p: Page, name: string) => p.getByRole('button', { name, exact: true })
const snap = (p: Page, name: string) =>
  p.screenshot({ path: '../.local/browser-proof/' + (process.env.QA_PREFIX ?? '') + name + '.png' })
let errors: string[]
test.beforeEach(({ page }) => {
  errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('response', (r) => {
    if (r.status() >= 500) errors.push(r.status() + ' ' + new URL(r.url()).pathname)
  })
})
test.afterEach(() => expect(errors).toEqual([]))

async function login(p: Page, role: string, origin = '', tenant?: string) {
  const a = accounts.find((item: { roles: string[]; tenant: string }) =>
    item.roles.includes(role) && (!tenant || item.tenant === tenant))
  await p.goto(origin + '/login')
  await p.getByLabel('Workspace code').fill(a.tenant)
  await p.getByLabel('Email address').fill(a.email)
  await p.getByLabel('Password').fill(a.password)
  const submit = async () => {
    const response = p.waitForResponse(r => r.url().endsWith('/api/auth/login'))
    await button(p, 'Sign in to workspace').click()
    return response
  }
  const response = await submit()
  if (response.status() === 429) {
    const seconds = Number(await response.headerValue('Retry-After') || 60)
    await new Promise(resolve => setTimeout(resolve, seconds * 1000))
    expect((await submit()).ok()).toBeTruthy()
  }
  await expect(p).toHaveURL(/workspace$/)
  await expect(p.getByText('Services ready')).toBeVisible()
  await expect(p.getByRole('link', { name: 'Knowledge', exact: true })).toHaveAttribute('aria-current', 'page')
}

async function logout(p: Page) {
  const origin = new URL(p.url()).origin
  await button(p, 'Sign out').click()
  await expect(p).toHaveURL(/\/$/)
  await p.goto(origin + '/workspace')
  await expect(p).toHaveURL(/login$/)
}

async function ask(p: Page, q: string, answer: RegExp) {
  await p.getByRole('link', { name: 'Knowledge', exact: true }).click()
  await p.getByLabel('Question').fill(q)
  const response = p.waitForResponse((r) => r.url().endsWith('/knowledge/query/stream'))
  await p.getByRole('button', { name: /Find answer/ }).click()
  expect((await response).status()).toBe(200)
  await expect(p.locator('.answer-text')).toHaveText(answer)
}

async function tool(p: Page, name: string, fields: Record<string, string> = {}) {
  await p.getByRole('link', { name: 'Tools', exact: true }).click()
  await p.locator('#tools select').first().selectOption(name)
  for (const [key, value] of Object.entries(fields)) {
    const input = p.locator('#tools').getByLabel(key)
    if (key === 'status' || key === 'reason') await input.selectOption(value)
    else await input.fill(value)
  }
}
async function run(p: Page, write = false) {
  if (write) await p.getByLabel('Confirm this write').check()
  const response = p.waitForResponse((r) => r.url().endsWith('/tools/invoke'))
  await button(p, 'Run tool').click()
  expect((await response).status()).toBe(200)
  await expect(p.locator('.tool-result')).toBeVisible()
  return JSON.parse(await p.locator('.tool-result').innerText())
}

test('public navigation, animated waves and login on the running site', async ({ page: p }) => {
  await p.emulateMedia({ reducedMotion: 'no-preference' })
  await p.goto('/')
  await expect(p.locator('canvas')).toBeVisible()
  await p.mouse.move(1020, 470)
  await p.mouse.click(1020, 470)
  await expect(p.getByRole('button', { name: /^(pause|play) waves$/i })).toHaveCount(0)
  await snap(p, 'wave')
  await p.getByRole('link', { name: 'Platform', exact: true }).click()
  await expect(p.locator('#platform')).toBeInViewport()
  await p.getByRole('link', { name: 'Workflow' }).click()
  await p.getByRole('button', { name: /Request approval/ }).click()
  await expect(p.locator('.example-sheet')).toContainText('₹4,500')
  await p.getByRole('button', { name: /Verify the receipt/ }).click()
  await expect(p.locator('.example-sheet')).toContainText('Original receipt returned')
  await p.getByRole('link', { name: 'Security' }).click()
  await p.getByText('Can a search change an order?').click()
  await expect(p.getByText(/Order lookups use/)).toBeVisible()
  await p.getByRole('link', { name: 'Login' }).click()
  await expect(p.getByLabel('Workspace code')).toBeVisible()
  await expect(p.locator('canvas')).toBeVisible()
  await p.waitForFunction(() => (document.querySelector('canvas')?.width ?? 0) > 800)
  await p.evaluate(
    () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
  )
  await expect(p.getByRole('button', { name: /^(pause|play) waves$/i })).toHaveCount(0)
  await snap(p, 'login')
  await p.getByRole('link', { name: 'Overview' }).click()
  await expect(p.locator('#landing-title')).toBeVisible()
  await login(p, 'support_agent')
  await ask(p, 'What evidence should I collect for damaged goods?', /photographs/i)
  await logout(p)
})

test('mobile, keyboard navigation and reduced motion', async ({ page: p }) => {
  await p.setViewportSize({ width: 375, height: 812 })
  await p.goto('/')
  await expect(p.locator('.static-field')).toBeVisible()
  await expect(p.locator('canvas')).toHaveCount(0)
  await snap(p, 'mobile')
  await button(p, 'Menu').click()
  await p.keyboard.press('Escape')
  await expect(button(p, 'Menu')).toBeFocused()
  await button(p, 'Menu').click()
  await p.getByRole('link', { name: 'Workflow' }).click()
  await expect(p.locator('#workflow')).toBeInViewport()
  await expect(p.locator('#sections')).toBeHidden()
  await p.getByRole('link', { name: 'Login' }).click()
  await button(p, 'Sign in to workspace').click()
  await expect(p.getByLabel('Workspace code')).toBeFocused()
  await login(p, 'support_agent')
  await p.reload()
  await expect(p.getByText('Services ready')).toBeVisible()
  await expect(p.locator('#traces')).toHaveCount(0)
  await ask(p, 'What evidence should I collect for damaged goods?', /photographs.*replacement ticket/is)
  await p.locator('.source summary').first().click()
  await expect(p.locator('.source p').first()).toContainText('photographs')
  await p.locator('.answer-panel').scrollIntoViewIfNeeded()
  await snap(p, 'support')
  expect(await p.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375)
  await ask(p, 'What is the office rent?', /Insufficient/)
  await expect(p.locator('.source')).toHaveCount(0)
  await logout(p)
})

test('orders, tickets, automatic boundary and replay', async ({ page: p }) => {
  await login(p, 'support_agent')
  await tool(p, 'get_order', { reference: 'order_104' })
  expect((await run(p)).total_paise).toBe(450000)
  await tool(p, 'get_refund_policy')
  expect((await run(p)).currency).toBe('INR')
  await tool(p, 'update_ticket', { reference: 'ticket_105', status: 'in_progress' })
  expect((await run(p, true)).status).toBe('in_progress')
  await tool(p, 'search_tickets', { query: 'Late', limit: '1' })
  expect((await run(p)).tickets[0].status).toBe('in_progress')
  await tool(p, 'draft_refund', { 'order reference': 'order_104', Amount: '100000' })
  await expect(button(p, 'Run tool')).toBeDisabled()
  const receipt = await run(p, true)
  expect(receipt.status).toBe('draft')
  expect(await run(p, true)).toEqual(receipt)
  await logout(p)
})

test('refund review, edited approvals and rejection across roles', async ({ page: p }) => {
  await login(p, 'support_agent')
  const amounts = ['450000', '125000', '100001']
  for (const amount of amounts) {
    await tool(p, 'draft_refund', { 'order reference': 'order_104', Amount: amount })
    await button(p, 'Generate new key').click()
    expect((await run(p, true)).status).toBe('pending_approval')
    await p.getByRole('link', { name: 'Open the approval inbox' }).click()
    await expect(p.locator('.approval-card').first()).toBeVisible()
    await expect(button(p, 'Approve draft')).toHaveCount(0)
  }
  await logout(p)
  await login(p, 'billing_lead')
  await p.getByRole('link', { name: 'Approvals', exact: true }).click()
  const card = (money: string) => p.locator('.approval-card').filter({ hasText: money }).first()
  await card('4,500.00').getByText('Approve draft').click()
  await expect(card('4,500.00')).toHaveCount(0)
  await card('1,250.00').getByText('Edit and approve').click()
  await p.getByLabel('Amount in paise').fill('450001')
  await button(p, 'Approve edited draft').click()
  await expect(p.getByText('The amount exceeds the order total.')).toBeVisible()
  await p.getByLabel('Amount in paise').fill('115000')
  await button(p, 'Approve edited draft').click()
  await expect(card('1,250.00')).toHaveCount(0)
  await card('1,000.01').getByText('Reject').click()
  await expect(p.getByText('Request rejected.')).toBeVisible()
  await p.locator('#approvals select').first().selectOption('approved')
  await expect(card('1,150.00')).toContainText('Originally submitted')
  await p.locator('#approvals').scrollIntoViewIfNeeded()
  await snap(p, 'approvals')
  expect.soft(await p.locator('#approvals .notice').count()).toEqual(0)
  await logout(p)
  await login(p, 'support_agent')
  await p.getByRole('link', { name: 'Approvals', exact: true }).click()
  await p.locator('#approvals select').first().selectOption('rejected')
  await expect(card('1,000.01')).toBeVisible()
  await logout(p)
})

test('admin ingestion, citations, audit, cost, traces and evaluations', async ({ page: p }) => {
  await login(p, 'admin')
  await ask(p, 'How many days does Northstar allow for refunds?', /14 days/)
  await p.getByText('Index a document').click()
  const key = 'qa-' + randomUUID()
  await p.getByLabel('Document key').fill(key)
  await p.getByLabel('Title', { exact: true }).fill('Warehouse dispatch')
  await p.getByLabel('Entire workspace').check()
  await p.getByLabel('Document text').fill('The warehouse dispatch desk opens at 8 AM every Tuesday.')
  await button(p, 'Index document').click()
  await expect(p.locator('#knowledge .approval-card').filter({ hasText: key }).first()).toContainText('indexed')
  await button(p, 'Index document').click()
  await expect(p.locator('#knowledge .approval-card').filter({ hasText: key }).first()).toContainText('unchanged')
  await p.getByLabel('Version').fill('2')
  await p
    .locator('input[type=file]')
    .setInputFiles({
      name: 'dispatch.md',
      mimeType: 'text/markdown',
      buffer: Buffer.from('The warehouse dispatch desk opens at 9 AM every Tuesday.'),
    })
  await button(p, 'Index document').click()
  await expect(p.locator('#knowledge .approval-card').filter({ hasText: key }).first()).toContainText('v2')
  await expect(p.locator('#knowledge .approval-card').filter({ hasText: key }).first()).toContainText('indexed')
  await ask(p, 'When does the warehouse dispatch desk open on Tuesday?', /9 AM/)
  await expect(p.locator('.source').first()).toContainText('v2')
  await tool(p, 'get_refund_policy')
  await run(p)
  await p.getByText('Workspace audit log').click()
  await button(p, 'Refresh records').click()
  await expect(p.locator('.audit-list')).toContainText('get_refund_policy')
  await p.getByRole('link', { name: 'Models' }).click()
  await expect(p.getByText('Monthly limit')).toBeVisible()
  await button(p, 'Refresh model metrics').click()
  await expect(p.getByText('Estimated spend')).toBeVisible()
  await p.getByRole('link', { name: 'Traces', exact: true }).click()
  await button(p, 'Refresh traces').click()
  await p.locator('.trace-list button').filter({ hasText: 'knowledge' }).first().click()
  await expect(p.locator('.trace-detail')).toContainText('rerank')
  await p.locator('#traces').scrollIntoViewIfNeeded()
  await snap(p, 'traces')
  await p.getByRole('link', { name: 'Evaluations', exact: true }).click()
  await button(p, 'Run evaluations').click()
  await expect(p.locator('.eval-summary')).toContainText('Passed')
  await expect(p.locator('.eval-grid article')).toHaveCount(6)
  await p.reload()
  await expect(p.locator('.eval-summary')).toContainText('82 cases')
  await p.locator('#evaluations').scrollIntoViewIfNeeded()
  await snap(p, 'evaluations')
  await logout(p)
})

test('a changed refund must be confirmed again and must not show its previous receipt', async ({
  page: p,
}) => {
  await login(p, 'support_agent')
  await tool(p, 'draft_refund', { 'order reference': 'order_104', Amount: '50000' })
  await p.getByLabel('Confirm this write').check()
  await p.getByLabel('Amount (paise').fill('60000')
  await p.locator('#tools').scrollIntoViewIfNeeded()
  await snap(p, 'confirmation')
  expect.soft(await button(p, 'Run tool').isDisabled()).toBe(true)
  await run(p, true)
  await button(p, 'Generate new key').click()
  await p.getByLabel('Amount (paise').fill('250000')
  await p.locator('#tools').scrollIntoViewIfNeeded()
  await snap(p, 'old-receipt')
  expect.soft(await p.locator('.tool-result').count()).toBe(0)
  await logout(p)
})

test('follow-up question, refund wording and scope of the answer', async ({ page: p }) => {
  await login(p, 'support_agent')
  await ask(p, 'How long after delivery can a customer request a refund?', /30 days/)
  await p.getByLabel('Question').fill('When does express shipping arrive?')
  await p.locator('#knowledge').scrollIntoViewIfNeeded()
  await snap(p, 'previous-answer')
  expect.soft(await p.locator('.answer-text').count()).toBe(0)
  await ask(p, 'How quickly does express shipping arrive?', /Express shipping/)
  await p.locator('#knowledge').scrollIntoViewIfNeeded()
  await snap(p, 'shipping')
  await logout(p)
})

// Exercise the rendered answer as well as retrieval. A top-three match alone
// does not guarantee that the final text contains the requested fact.
const knowledgeChecks: Record<string, [string, RegExp | null][]> = {
  support_agent: [
    ['How long after delivery can a customer request a refund?', /30 days/],
    ['What approval is needed for a refund above ₹1,000?', /billing lead/i],
    ['What evidence should I collect for damaged goods?', /photographs/i],
    ['How quickly does express shipping arrive?', /1 to 2 business days/],
    ['When should a support ticket be reopened?', /same issue returns/],
    [
      'Where does an approved refund go and how long does it take?',
      /original payment method within 5 to 10 business days/,
    ],
    ['When is carrier tracking available?', /carrier collects the parcel/],
    ['What is the executive bonus formula?', null],
    ['When does the billing team close monthly settlement?', null],
    ['What is the company policy for lunar mining permits?', null],
    ['What is the refund window?', /30 days/],
    ['What is the refund policy?', /30 days/],
    ['Who approves refunds?', /billing lead/i],
    ['Does the refund policy cover electronics?', null],
  ],
  billing_lead: [
    ['When does monthly settlement close?', /third business day/i],
    ['What must be reconciled before closing the billing period?', /failed payouts/i],
  ],
  admin: [
    ['How many days does Northstar allow for refunds?', /14 days/],
    ['When is weekly inventory reconciliation?', /Friday/],
    ['Are Northstar refunds paid as store credit?', /store credit/i],
    ['What is the Acme executive compensation schedule?', null],
  ],
}

for (const [role, checks] of Object.entries(knowledgeChecks)) {
  test('rendered facts, citations and refusals for ' + role, async ({ page: p }) => {
    await login(p, role)
    const results = []
    for (const [question, fact] of checks) {
      await ask(p, question, /./)
      const answer = await p.locator('.answer-text').innerText()
      const sources = await p.locator('.source summary').allTextContents()
      results.push({ question, answer, sources })
      expect.soft(answer, question).toMatch(fact ?? /Insufficient authorized evidence/)
      expect.soft(sources.length > 0, question).toBe(fact !== null)
      if (question === 'What is the refund window?') {
        await p.locator('#knowledge').scrollIntoViewIfNeeded()
        await snap(p, 'short-query')
      }
    }
    writeFileSync('../.local/' + role + '-answers.json', JSON.stringify(results, null, 2))
    await logout(p)
  })
}

test('opening a newly submitted request from approval history switches to pending', async ({ page: p }) => {
  await login(p, 'support_agent')
  await p.getByRole('link', { name: 'Approvals', exact: true }).click()
  await p.locator('#approvals select').selectOption('approved')
  await tool(p, 'draft_refund', { 'order reference': 'order_104', Amount: '212345' })
  await run(p, true)
  await p.getByRole('link', { name: 'Open the approval inbox' }).click()
  await expect(p.locator('#approvals')).toBeInViewport()
  await p.locator('#approvals').scrollIntoViewIfNeeded()
  await snap(p, 'inbox-filter')
  expect.soft(await p.locator('#approvals select').inputValue()).toBe('pending')
  await expect(p.locator('#approvals')).toContainText('2,123.45')
  await logout(p)
})

test('Northstar policy, draft threshold, self review and admin layout', async ({ page: p }) => {
  await login(p, 'admin')
  await ask(p, 'How many days does Northstar allow for refunds?', /14 days/)
  await p.locator('.source summary').first().click()
  await p.locator('.answer-panel').scrollIntoViewIfNeeded()
  await snap(p, 'northstar-policy')
  await tool(p, 'draft_refund', { 'order reference': 'order_201', Amount: '120000' })
  expect((await run(p, true)).status).toBe('pending_approval')
  await p.getByRole('link', { name: 'Open the approval inbox' }).click()
  await expect(p.locator('#approvals .approval-card').first()).toContainText('1,200.00')
  const createdAt = await p.locator('#approvals .approval-card time').first().getAttribute('datetime')
  await expect(button(p, 'Approve draft')).toHaveCount(0)
  await p.locator('#approvals').scrollIntoViewIfNeeded()
  await snap(p, 'northstar-inbox')
  await logout(p)
  await login(p, 'billing_lead', '', 'northstar')
  await p.getByRole('link', { name: 'Approvals', exact: true }).click()
  const pending = p.locator('#approvals .approval-card').filter({ has: p.locator(`time[datetime="${createdAt}"]`) })
  await pending.getByRole('button', { name: 'Approve draft', exact: true }).click()
  await expect(pending).toHaveCount(0)
  await p.locator('#approvals select').selectOption('approved')
  await expect(pending).toContainText('1,200.00')
  await logout(p)
  await login(p, 'admin')
  await p.setViewportSize({ width: 360, height: 780 })
  await p.getByRole('link', { name: 'Models' }).click()
  await expect(p.getByText('Estimated spend')).toBeVisible()
  await p.getByRole('link', { name: 'Traces' }).click()
  await button(p, 'Refresh traces').click()
  await p.getByRole('link', { name: 'Evaluations' }).click()
  await button(p, 'Run evaluations').click()
  await expect(p.locator('.eval-summary')).toContainText('Passed')
  await p.locator('#evaluations').scrollIntoViewIfNeeded()
  await snap(p, 'mobile-admin')
  expect(await p.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
  await logout(p)
})

test('invalid order, over-limit draft, login error, and recovery after reload', async ({ page: p }) => {
  await p.goto('/login')
  await p.getByLabel('Workspace code').fill('acme')
  await p.getByLabel('Email address').fill('nobody@example.test')
  await p.getByLabel('Password').fill('demo-error-only')
  await button(p, 'Sign in to workspace').click()
  await expect(p.getByRole('alert')).toBeVisible()
  await login(p, 'billing_lead')
  await tool(p, 'get_order', { reference: 'missing_demo_order' })
  await button(p, 'Run tool').click()
  await expect(p.locator('#tools [role=alert]')).toBeVisible()
  await tool(p, 'draft_refund', { 'order reference': 'order_105', Amount: '85001' })
  await p.getByLabel('Confirm this write').check()
  await button(p, 'Run tool').click()
  await expect(p.locator('#tools [role=alert]')).toBeVisible()
  await p.locator('#tools [role=alert]').scrollIntoViewIfNeeded()
  await snap(p, 'draft-error')
  await expect(p.locator('#tools [role=alert]')).toContainText('exceeds the order total')
  await p.reload()
  await expect(p.getByText('Services ready')).toBeVisible()
  await logout(p)
})

test('billing documents follow role changes and expired sessions require login', async ({ page: p }) => {
  await login(p, 'billing_lead')
  await ask(p, 'When does monthly settlement close?', /third business day/i)
  await expect(p.locator('.source').first()).toContainText('Billing month-end close')
  await logout(p)
  await login(p, 'support_agent')
  await ask(p, 'When does the billing team close monthly settlement?', /Insufficient/)
  await expect(p.locator('.source')).toHaveCount(0)
  await expect(p.getByText('Index a document')).toHaveCount(0)
  await p.context().clearCookies()
  await p.reload()
  await expect(p).toHaveURL(/login$/)
  await expect(p.locator('#knowledge')).toHaveCount(0)
})

test('restricted PDF upload, invalid file recovery and cross-workspace search', async ({ page: p }) => {
  await login(p, 'admin')
  await p.getByText('Index a document').click()
  const documentKey = 'qa-' + randomUUID()
  await p.getByLabel('Document key').fill(documentKey)
  await p.getByLabel('Title', { exact: true }).fill('Orchard inspection')
  await p.getByLabel('Entire workspace').check()
  await p.getByLabel('Sensitivity').selectOption('restricted')
  await expect(p.getByLabel('Entire workspace')).not.toBeChecked()
  await expect(p.getByLabel('Entire workspace')).toBeDisabled()
  await p.getByLabel('Allowed groups').fill('operations')
  const upload = p.locator('input[type=file]')
  await upload.setInputFiles({ name: 'blank.txt', mimeType: 'text/plain', buffer: Buffer.from(' ') })
  await button(p, 'Index document').click()
  await expect(p.locator('#knowledge [role=alert]')).toBeVisible()
  const doc = await p.context().newPage()
  await doc.setContent('<p>Orchard inspection starts at noon on Saturday.</p>')
  const buffer = await doc.pdf()
  await doc.close()
  await upload.setInputFiles({ name: 'inspection.pdf', mimeType: 'application/pdf', buffer })
  await button(p, 'Index document').click()
  await expect(p.locator('#knowledge .approval-card').filter({ hasText: documentKey })).toContainText('indexed')
  const question = 'When does orchard inspection start?'
  await ask(p, question, /noon on Saturday/i)
  await expect(p.locator('.source').first()).toContainText('Orchard inspection')
  await logout(p)
  await login(p, 'support_agent')
  await ask(p, question, /Insufficient/)
  await expect(p.locator('.source')).toHaveCount(0)
  await logout(p)
})
