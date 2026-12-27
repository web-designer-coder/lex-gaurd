import { useEffect, useState, type FormEvent } from 'react'
import { api, type ShopifyOrder, type ShopifyRefund, type ShopifyStatus } from './api'

const money = new Intl.NumberFormat(undefined, { style: 'currency', currency: 'INR' })
const errors: Record<string, string> = {
  shopify_development_store_required: 'Connect a Shopify development store to use the sandbox.',
  shopify_test_order_required: 'This order is not marked as a test order in Shopify.',
  shopify_test_payment_required: 'This payment is not marked as a test transaction.',
  shopify_currency_unsupported: 'The current refund policy requires INR for both store and customer currency.',
  shopify_amount_exceeds_available: 'Shopify has insufficient refundable funds for this amount.',
  shopify_order_not_found: 'No matching order was found in the connected store.',
  shopify_access_denied: 'Shopify denied access. Check the app token and order permissions.',
  shopify_token_exchange_failed: 'Shopify could not issue an access token. Check the app credentials, installation and organization.',
  shopify_invalid_client_secret: 'Shopify rejected the Client Secret. Recopy it from the installed app’s settings into the backend configuration.',
  shopify_app_not_installed: 'Install the Shopify app on the connected development store, approve its order permissions, then retry.',
  shopify_organization_mismatch: 'The Shopify app and development store must belong to the same organization.',
  shopify_order_scopes_required: 'The installed Shopify app needs write_orders permission to process test refunds.',
  shopify_refund_policy_missing: 'The policy version attached to this draft could not be found.',
  shopify_protected_order_access_required: 'Shopify requires Level 1 protected customer data access for orders. Enable Customer data in the app’s Access requests.',
  shopify_api_version_mismatch: 'Shopify returned a different API version. Update the connection configuration.',
  shopify_other_refund_unsettled: 'Refresh the unresolved refund for this order before sending another.',
  shopify_import_required: 'Import this order from the connected Shopify store first.',
  shopify_unavailable: 'Shopify is unavailable. Check the connection and try again.',
  shopify_rate_limited: 'Shopify is busy. Wait before trying again.',
  shopify_retry_window_expired: 'The 24-hour retry window has expired. Reconcile the refund in Shopify before any further payment action.',
  shopify_refund_rejected: 'Shopify rejected the refund. Check its payment and available refundable amount.',
}
function explain(error: unknown) {
  return error instanceof Error ? errors[error.message] ?? error.message : 'The request could not be completed.'
}

export function ShopifyPanel({ onApprovalChange }: { onApprovalChange: () => void }) {
  const [connection, setConnection] = useState<ShopifyStatus | null>(null)
  const [orders, setOrders] = useState<ShopifyOrder[]>([])
  const [refunds, setRefunds] = useState<ShopifyRefund[]>([])
  const [orderId, setOrderId] = useState('')
  const [reference, setReference] = useState('')
  const [amount, setAmount] = useState('')
  const [reason, setReason] = useState('damaged')
  const [confirmed, setConfirmed] = useState<string | null>(null)
  const [proposalKey, setProposalKey] = useState(() => crypto.randomUUID())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [pending, setPending] = useState(false)

  useEffect(() => {
    let live = true
    api.shopifyStatus().then(value => { if (live) setConnection(value) })
      .catch(err => { if (live) setError(explain(err)) })
    return () => { live = false }
  }, [])

  async function load() {
    const [a, b] = await Promise.all([api.shopifyOrders(), api.shopifyRefunds()])
    setOrders(a.orders)
    setRefunds(b.refunds)
  }
  async function perform(work: () => Promise<void>) {
    if (busy) return
    setBusy(true); setError(''); setNotice(''); setConfirmed(null)
    try { await work() }
    catch (err) { setError(explain(err)) }
    finally { setBusy(false) }
  }
  function edit() {
    setProposalKey(crypto.randomUUID())
    setNotice(''); setPending(false)
  }
  async function propose(event: FormEvent) {
    event.preventDefault()
    await perform(async () => {
      const { result } = await api.invoke('draft_refund', {
        order_reference: reference, amount_paise: Number(amount), reason, idempotency_key: proposalKey,
      })
      const receipt = result as { status: string; policy_version?: number }
      const review = receipt.status === 'pending_approval'
      setPending(review)
      const confirmation = review ? 'Proposal submitted for approval.' : 'Refund draft is ready. No refund has been sent to Shopify.'
      setNotice(receipt.policy_version ? `${confirmation} Policy v${receipt.policy_version}.` : confirmation)
      if (review) onApprovalChange()
      await load()
    })
  }
  async function send(refund: ShopifyRefund, refresh: boolean) {
    await perform(async () => {
      const result = await api.shopifyExecute(refund.id, refresh)
      if (result.error_code) setError(errors[result.error_code] ?? result.error_code)
      const messages: Record<string, string> = {
        succeeded: 'Shopify confirmed the test refund.',
        pending: 'Shopify accepted the refund. Payment processing is pending. Refresh its status.',
        unknown: 'The outcome is unresolved. Refresh to reconcile before taking another action. Retries reuse the saved request for up to 24 hours.',
        failed: 'Shopify reported a failed refund transaction. Review the payment in the development store.',
        rejected: 'Shopify rejected the refund. Review the order and payment in the development store.',
      }
      setNotice(messages[result.status] ?? 'Refund status updated.')
      await load()
    })
  }

  return <section id="shopify" className="knowledge-section" aria-labelledby="shopify-title">
    <div className="panel-top"><span className="small-square" /> Connected commerce</div>
    <h2 id="shopify-title">Shopify sandbox</h2>
    <p className="panel-description">Import a test order, propose a refund, and track the approved action through Shopify.</p>
    {error && <p className="error" role="alert">{error}</p>}
    {!connection && !error && <p role="status">Checking connection configuration…</p>}
    {connection && !connection.configured && <p className="panel-description">No Shopify development store is connected to this workspace.</p>}
    {connection?.configured && <>
      <p className="panel-description">{connection.domain} · API {connection.api_version} · INR test orders</p>
      <div className="approval-actions">
        <button className="secondary" disabled={busy} onClick={() => void perform(async () => {
          await api.shopifyCheck(); setNotice('Development store connection verified.'); await load()
        })}>Check Shopify connection</button>
        <button className="secondary" disabled={busy} onClick={() => void perform(load)}>Refresh Shopify records</button>
      </div>
      <form className="knowledge-form" onSubmit={event => {
        event.preventDefault()
        void perform(async () => {
          const order = await api.shopifyImport(orderId)
          setReference(order.reference); edit()
          setNotice('Test order imported. It is available to the scoped business tools.')
          await load()
        })
      }}>
        <label>Shopify order ID<input value={orderId} disabled={busy} onChange={e => setOrderId(e.target.value)}
          inputMode="numeric" pattern="[1-9][0-9]{0,19}" required /></label>
        <button className="primary" disabled={busy}>Import test order</button>
      </form>
      {orders.length > 0 && <form className="knowledge-form" onSubmit={event => void propose(event)}>
        <label>Imported order<select value={reference} required disabled={busy} onChange={e => { setReference(e.target.value); edit() }}>
          <option value="">Select an order</option>
          {orders.map(order => <option key={order.reference} value={order.reference}>
            {order.reference} · {money.format(order.total_paise / 100)}
          </option>)}
        </select></label>
        <label>Proposed amount in paise<input type="number" required min={1} max={1000000000} step={1}
          value={amount} disabled={busy} onChange={e => { setAmount(e.target.value); edit() }} /></label>
        <label>Refund reason<select value={reason} disabled={busy} onChange={e => { setReason(e.target.value); edit() }}>
          <option value="damaged">Damaged item</option><option value="late">Late delivery</option>
          <option value="duplicate">Duplicate charge</option><option value="other">Other</option>
        </select></label>
        <button className="primary" disabled={busy}>Propose refund</button>
      </form>}
      {notice && <p className="notice" role="status">{notice}</p>}
      {pending && <a href="#approvals" onClick={onApprovalChange}>Open the approval inbox</a>}
      {refunds.length > 0 && <ul className="approval-list">{refunds.map(refund => <li className="approval-card" key={refund.id}>
        <h3>{refund.order_reference}</h3>
        <p>{money.format(refund.amount_paise / 100)} · {refund.status.replaceAll('_', ' ')}</p>
        <p className="panel-description">Draft <span className="mono">{refund.id}</span>
          {refund.policy_version && <> · Policy v{refund.policy_version}</>}</p>
        {refund.external_refund_id && <p className="mono">{refund.external_refund_id}</p>}
        {connection.can_execute && ['ready', 'prepared', 'unknown'].includes(refund.status) && <>
          <label className="check"><input type="checkbox" disabled={busy} checked={confirmed === refund.id}
            onChange={e => setConfirmed(e.target.checked ? refund.id : null)} />Confirm this test refund</label>
          <button className="primary" disabled={busy || confirmed !== refund.id}
            onClick={() => void send(refund, false)}>Send test refund</button>
        </>}
        {connection.can_execute && ['unknown', 'pending', 'prepared'].includes(refund.status) &&
          <button className="secondary" disabled={busy} onClick={() => void send(refund, true)}>Refresh refund status</button>}
      </li>)}</ul>}
      {!refunds.length && <p className="panel-description">Refresh records after approval to see drafts ready for Shopify.</p>}
    </>}
  </section>
}
