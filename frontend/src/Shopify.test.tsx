// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from './api'
import { ShopifyPanel } from './Shopify'

vi.mock('./api', () => ({ api: {
  shopifyStatus: vi.fn(), shopifyCheck: vi.fn(), shopifyOrders: vi.fn(),
  shopifyImport: vi.fn(), shopifyRefunds: vi.fn(), shopifyExecute: vi.fn(), invoke: vi.fn(),
} }))
afterEach(() => { cleanup(); vi.resetAllMocks() })

function connected() {
  vi.mocked(api.shopifyStatus).mockResolvedValue({
    configured: true, domain: 'fixture.myshopify.com', api_version: '2026-10', can_execute: true,
  })
  vi.mocked(api.shopifyCheck).mockResolvedValue({ development_store: true })
  vi.mocked(api.shopifyOrders).mockResolvedValue({
    orders: [{ reference: 'shopify_101', total_paise: 500000, status: 'paid' }],
  })
  vi.mocked(api.shopifyRefunds).mockResolvedValue({ refunds: [] })
}

it('shows the actual unconfigured state without import or payment controls', async () => {
  vi.mocked(api.shopifyStatus).mockResolvedValue({ configured: false })
  render(<ShopifyPanel onApprovalChange={vi.fn()} />)
  expect(await screen.findByText(/No Shopify development store/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Import test order' })).toBeNull()
})

it('imports an order and submits the user amount to the existing approval workflow', async () => {
  connected()
  vi.mocked(api.shopifyImport).mockResolvedValue({ reference: 'shopify_101', total_paise: 500000, status: 'paid' })
  vi.mocked(api.invoke).mockResolvedValue({ result: { status: 'pending_approval' } })
  const changed = vi.fn()
  render(<ShopifyPanel onApprovalChange={changed} />)
  fireEvent.change(await screen.findByLabelText('Shopify order ID'), { target: { value: '101' } })
  fireEvent.click(screen.getByRole('button', { name: 'Import test order' }))
  fireEvent.change(await screen.findByLabelText('Proposed amount in paise'), { target: { value: '125000' } })
  fireEvent.click(screen.getByRole('button', { name: 'Propose refund' }))
  await waitFor(() => expect(api.invoke).toHaveBeenCalledWith('draft_refund', {
    order_reference: 'shopify_101', amount_paise: 125000, reason: 'damaged',
    idempotency_key: expect.any(String),
  }))
  expect(await screen.findByText('Proposal submitted for approval.')).toBeTruthy()
  expect(changed).toHaveBeenCalled()
  expect(api.shopifyExecute).not.toHaveBeenCalled()
})

it('requires confirmation and reports pending payment without claiming success', async () => {
  connected()
  const draft = { id: 'draft-1', order_reference: 'shopify_101', amount_paise: 50000,
    status: 'ready', external_refund_id: null }
  vi.mocked(api.shopifyRefunds).mockResolvedValueOnce({ refunds: [draft] })
    .mockResolvedValue({ refunds: [{ ...draft, status: 'pending' }] })
  vi.mocked(api.shopifyExecute).mockResolvedValue({ status: 'pending' })
  render(<ShopifyPanel onApprovalChange={vi.fn()} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Refresh Shopify records' }))
  const send = await screen.findByRole('button', { name: 'Send test refund' }) as HTMLButtonElement
  expect(send.disabled).toBe(true)
  fireEvent.click(screen.getByLabelText('Confirm this test refund'))
  expect(send.disabled).toBe(false)
  fireEvent.click(send)
  expect(await screen.findByText(/Payment processing is pending/)).toBeTruthy()
  expect(api.shopifyExecute).toHaveBeenCalledWith('draft-1', false)
})
