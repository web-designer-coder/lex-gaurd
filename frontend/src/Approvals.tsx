import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, type ApprovalStatus, type ApprovalTask, type RefundReason, type Review } from './api'

const pageSize = 20
const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' })
const reasons: Record<RefundReason, string> = {
  damaged: 'Damaged item', late: 'Late delivery', duplicate: 'Duplicate charge', other: 'Other',
}

function ApprovalCard({ task, canReview, onResolved }: {
  task: ApprovalTask; canReview: boolean; onResolved: (message: string) => void
}) {
  const [editing, setEditing] = useState(false)
  const [amount, setAmount] = useState(String(task.proposed_args.amount_paise))
  const [reason, setReason] = useState(task.proposed_args.reason)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const attempt = useRef<{ payload: string; key: string } | null>(null)
  const proposal = task.edited_args ?? task.proposed_args

  async function submit(decision: Review) {
    if (busy) return
    const payload = JSON.stringify(decision)
    if (attempt.current?.payload !== payload) {
      attempt.current = { payload, key: crypto.randomUUID() }
    }
    setBusy(true)
    setError('')
    try {
      const { result } = await api.review(task.id, decision, attempt.current.key)
      onResolved(result.approval_state === 'approved' ? 'Approved. The refund draft was created.' : 'Request rejected.')
    } catch (err) {
      if (err instanceof ApiError && err.message === 'approval_already_resolved') {
        onResolved('This request has already been reviewed.')
      } else {
        const messages: Record<string, string> = {
          amount_exceeds_order: 'The amount exceeds the order total.',
          requester_access_revoked: 'The requester no longer has permission to draft refunds.',
        }
        setError(err instanceof Error ? messages[err.message] ?? err.message : 'Could not save the decision.')
      }
    } finally {
      setBusy(false)
    }
  }

  function saveEdit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void submit({ action: 'edit', amount_paise: Number(amount), reason })
  }

  return <li className="approval-card">
    <div className="approval-card-heading">
      <h3>Refund for <span className="mono">{proposal.order_reference}</span></h3>
      <span className={`approval-state ${task.status}`}>{task.status}</span>
    </div>
    <p className="approval-amount">{money.format(proposal.amount_paise / 100)} <small>{reasons[proposal.reason]}</small></p>
    {task.edited_args && <p className="panel-description">
      Originally submitted for {money.format(task.proposed_args.amount_paise / 100)} · {reasons[task.proposed_args.reason]}
    </p>}
    <p className="panel-description">
      Requested by {task.requester_name ?? 'Workspace member'} on{' '}
      <time dateTime={task.created_at}>{new Date(task.created_at).toLocaleString()}</time>
      {task.policy_version && <> · Policy v{task.policy_version}</>}
      {task.result?.draft_id && <> · Draft <span className="mono">{task.result.draft_id}</span></>}
    </p>
    {task.status === 'pending' && canReview && (editing ?
      <form onSubmit={saveEdit} className="approval-edit">
        <label>Amount in paise <input type="number" min="1" max="1000000000" step="1" required
          value={amount} disabled={busy} onChange={event => setAmount(event.target.value)} /></label>
        <label>Reason <select value={reason} disabled={busy} onChange={event => setReason(event.target.value as RefundReason)}>
          {Object.entries(reasons).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        <div className="approval-actions">
          <button type="submit" className="primary" disabled={busy}>Approve edited draft</button>
          <button type="button" className="secondary" disabled={busy} onClick={() => setEditing(false)}>Cancel</button>
        </div>
      </form> :
      <div className="approval-actions">
        <button type="button" className="primary" disabled={busy} onClick={() => void submit({ action: 'approve' })}>Approve draft</button>
        <button type="button" className="secondary" disabled={busy} onClick={() => setEditing(true)}>Edit and approve</button>
        <button type="button" className="secondary" disabled={busy} onClick={() => void submit({ action: 'reject' })}>Reject</button>
      </div>)}
    {error && <p className="error" role="alert">{error}</p>}
  </li>
}

export function Approvals({ userId }: { userId: string }) {
  const [status, setStatus] = useState<ApprovalStatus>('pending')
  const [offset, setOffset] = useState(0)
  const [refresh, setRefresh] = useState(0)
  const [inbox, setInbox] = useState<Awaited<ReturnType<typeof api.approvals>> | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  useEffect(() => {
    let active = true
    api.approvals(status, offset).then(data => {
      if (active) { setInbox(data); setError('') }
    }).catch(err => {
      if (active) { setInbox(null); setError(err.message) }
    })
    return () => { active = false }
  }, [status, offset, refresh])

  function loadPage(next: number) {
    setNotice('')
    setInbox(null)
    setOffset(next)
  }

  return <section className="knowledge-section approval-inbox" id="approvals" aria-labelledby="approval-title">
    <div className="approval-toolbar">
      <h2 id="approval-title">Approval inbox</h2>
      <button className="secondary" onClick={() => setRefresh(value => value + 1)}>Refresh approvals</button>
    </div>
    <p className="panel-description">
      {inbox?.can_review ? 'Review refund drafts requested by other members of your workspace.' :
        'Track your requests for refund approval here.'}
    </p>
    <label className="approval-filter">Status
      <select value={status} onChange={event => { loadPage(0); setStatus(event.target.value as ApprovalStatus) }}>
        <option value="pending">Pending</option><option value="approved">Approved</option><option value="rejected">Rejected</option>
      </select>
    </label>
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p className="notice" role="status">{notice}</p>}
    {!inbox && !error && <p className="panel-description" role="status">Loading approvals…</p>}
    {inbox && (inbox.tasks.length ? <ul className="approval-list">
      {inbox.tasks.map(task => <ApprovalCard key={task.id} task={task}
        canReview={inbox.can_review && task.requester_id !== userId}
        onResolved={message => { setNotice(message); setRefresh(value => value + 1) }} />)}
    </ul> : <p className="panel-description">No {status} requests on this page.</p>)}
    {(offset > 0 || inbox?.has_more) && <div className="approval-actions">
      {offset > 0 && <button className="secondary" onClick={() => loadPage(offset - pageSize)}>Previous page</button>}
      {inbox?.has_more && <button className="secondary" onClick={() => loadPage(offset + pageSize)}>Next page</button>}
    </div>}
  </section>
}
