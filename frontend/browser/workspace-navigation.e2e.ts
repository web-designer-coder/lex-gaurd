import { readFileSync } from 'node:fs'
import { expect, test } from '@playwright/test'

test('workspace sections preserve drafts, history and role-specific navigation', async ({ page, baseURL }) => {
  if (baseURL !== 'http://localhost:15173') throw new Error('Use isolated QA')
  const accounts = JSON.parse(readFileSync('../.local/credentials.json', 'utf8')) as {
    email: string; roles: string[]; password: string; tenant: string
  }[]
  for (const role of ['admin', 'support_agent']) {
    const member = accounts.find(item => item.roles.includes(role))!
    await page.goto('/login')
    await page.getByLabel('Workspace code').fill(member.tenant)
    await page.getByLabel('Email address').fill(member.email)
    await page.getByLabel('Password').fill(member.password)
    await page.getByRole('button', { name: 'Sign in to workspace' }).click()
    const nav = page.getByRole('navigation', { name: 'Workspace sections' })
    const visibleSection = page.locator('.section-view:visible')
    await page.getByLabel('Question').fill('Keep this unfinished question')
    await nav.getByRole('link', { name: 'Tools', exact: true }).click()
    await expect(visibleSection).toHaveCount(1)
    await expect(visibleSection.getByRole('combobox', { name: 'Tool', exact: true })).toBeVisible()
    await page.goBack()
    await expect(page.getByLabel('Question')).toHaveValue('Keep this unfinished question')
    await expect(nav.getByRole('link', { name: 'Administration' })).toHaveCount(role === 'admin' ? 1 : 0)
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 900 })
      for (const link of await nav.getByRole('link').all()) {
        await link.click()
        await expect(link).toHaveAttribute('aria-current', 'page')
        await expect(visibleSection).toHaveCount(1)
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
      }
      if (role === 'admin') {
        await nav.getByRole('link', { name: 'Administration' }).click()
        await page.getByText('Invite a member', { exact: true }).click()
        await expect(page.getByLabel('Email address')).toBeVisible()
        await page.screenshot({ path: `../.local/browser-proof/workspace-admin-${width}.png` })
        await page.getByText('Invite a member', { exact: true }).click()
      }
    }
    await page.reload()
    await expect(nav.locator('[aria-current="page"]')).toHaveAttribute('href', new URL(page.url()).hash)
    await page.getByRole('button', { name: 'Sign out' }).click()
  }
})
