// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { Approvals } from './Approvals'
import { api, type ApprovalTask } from './api'

vi.mock('./api', () => ({ api: { approvals: vi.fn(), review: vi.fn() } }))
afterEach(() => { cleanup(); vi.resetAllMocks() })

const task: ApprovalTask = {
  id: 'request-1', requester_id: 'requester', requester_name: 'Support agent',
  status: 'pending', proposed_args: { order_reference: 'order_104', amount_paise: 450000, reason: 'damaged' },
  edited_args: null, created_at: '2026-01-01T09:00:00Z', resolved_at: null, result: null,
}

it('does not render review controls on the reviewer’s own request', async () => {
  vi.mocked(api.approvals).mockResolvedValue({ tasks: [task], can_review: true, has_more: false })
  render(<Approvals userId={task.requester_id} />)
  expect(await screen.findByText(task.proposed_args.order_reference)).toBeTruthy()
  expect(screen.queryByRole('button', { name: /approve/i })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Reject' })).toBeNull()
})

it('submits a typed edit and refreshes the inbox after approval', async () => {
  vi.mocked(api.approvals)
    .mockResolvedValueOnce({ tasks: [task], can_review: true, has_more: false })
    .mockResolvedValue({ tasks: [], can_review: true, has_more: false })
  vi.mocked(api.review).mockResolvedValue({ result: { approval_state: 'approved' } })
  render(<Approvals userId="reviewer" />)
  fireEvent.click(await screen.findByRole('button', { name: 'Edit and approve' }))
  fireEvent.change(screen.getByLabelText('Amount in paise'), { target: { value: '125000' } })
  fireEvent.change(screen.getByLabelText('Reason'), { target: { value: 'late' } })
  fireEvent.click(screen.getByRole('button', { name: 'Approve edited draft' }))
  await waitFor(() => expect(api.review).toHaveBeenCalledWith(task.id, {
    action: 'edit', amount_paise: 125000, reason: 'late',
  }, expect.any(String)))
  expect(await screen.findByText('Approved. The refund draft was created.')).toBeTruthy()
  expect(await screen.findByText('No pending requests on this page.')).toBeTruthy()
})
