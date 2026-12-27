import { useEffect, useState, type FormEvent } from 'react'
import { api, type RefundPolicy, type RefundPolicyVersion } from './api'

const inr = new Intl.NumberFormat('en-IN', {
  style: 'currency', currency: 'INR', minimumFractionDigits: 0, maximumFractionDigits: 2,
})

function describeLimit(limit: number) {
  return limit === 0 ? 'Every refund requires approval.' :
    `Drafts up to ${inr.format(limit / 100)} can be created automatically. Higher amounts require approval.`
}

function fromRupees(value: string) {
  if (!/^\d+(\.\d{1,2})?$/.test(value)) return NaN
  const [whole, decimal = ''] = value.split('.')
  return Number(whole) * 100 + Number(decimal.padEnd(2, '0'))
}

function failure(error: unknown) {
  return error instanceof Error ? error.message : 'The refund policy request failed.'
}

type PolicyHistory = Awaited<ReturnType<typeof api.refundPolicyHistory>>

export function RefundPolicyPanel({ admin }: { admin: boolean }) {
  const [policy, setPolicy] = useState<RefundPolicy>()
  const [history, setHistory] = useState<PolicyHistory>()
  const [mode, setMode] = useState<'limit' | 'all'>('limit')
  const [amount, setAmount] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [revision, setRevision] = useState(0)
  const [loading, setLoading] = useState(true)

  function setLimit(limit: number) {
    setMode(limit === 0 ? 'all' : 'limit')
    setAmount(limit === 0 ? '' : (limit / 100).toFixed(2))
  }

  useEffect(() => {
    let active = true
    setLoading(true)
    setError('')
    const pending = admin ? api.refundPolicyHistory() : api.refundPolicy()
    pending.then(result => {
      if (!active) return
      const latest = 'versions' in result ? result.versions[0] : result
      if ('versions' in result) setHistory(result)
      setPolicy(latest)
      setLimit(latest.automatic_limit_paise)
    }).catch(err => { if (active) setError(failure(err)) })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [admin, revision])

  const proposedLimit = mode === 'all' ? 0 : fromRupees(amount.trim())
  const invalid = !Number.isSafeInteger(proposedLimit) ||
    (mode === 'limit' && proposedLimit < 1) ||
    (history !== undefined && proposedLimit > history.maximum_automatic_limit_paise)

  async function publish(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!policy || busy || invalid || !note.trim()) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const published = await api.publishRefundPolicy({
        expected_version: policy.version, automatic_limit_paise: proposedLimit, change_note: note.trim(),
      })
      setPolicy(published)
      setLimit(published.automatic_limit_paise)
      setHistory(previous => previous && ({ ...previous, versions: [published, ...previous.versions] }))
      setNote('')
      setNotice(`Version ${published.version} is active for new refund proposals.`)
    } catch (err) {
      setError(failure(err))
    } finally {
      setBusy(false)
    }
  }

  async function earlier() {
    const before = history?.versions.at(-1)?.version
    if (before === undefined || busy) return
    setBusy(true)
    setError('')
    try {
      const page = await api.refundPolicyHistory(before)
      setHistory(previous => previous && ({ ...page, versions: [...previous.versions, ...page.versions] }))
    } catch (err) {
      setError(failure(err))
    } finally {
      setBusy(false)
    }
  }

  function useLimit(version: RefundPolicyVersion) {
    setLimit(version.automatic_limit_paise)
    setNote(`Restore the approval rule from version ${version.version}`)
    document.getElementById('refund-policy-mode')?.focus()
  }

  return <details open id="refund-policy" className="knowledge-section refund-policy">
    <summary><strong>Refund approval policy</strong>{policy && <span>Version {policy.version}</span>}</summary>
    {policy && <p className="panel-description">{describeLimit(policy.automatic_limit_paise)}</p>}
    <p className="panel-description">This rule controls refund routing. A separate reviewer approves requests that require review.</p>
    <button type="button" className="secondary" disabled={busy || loading}
      onClick={() => setRevision(value => value + 1)}>Reload policy</button>
    {loading && <p role="status">Loading policy…</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p className="notice" role="status">{notice}</p>}
    {admin && policy && history && <>
      <form className="knowledge-form" onSubmit={publish}>
        <p className="panel-description">Update your workspace policy documents separately so knowledge answers match the approval rule.</p>
        <label>Approval rule<select id="refund-policy-mode" value={mode} disabled={busy || loading}
          onChange={event => setMode(event.target.value as typeof mode)}>
          <option value="limit">Approval above a limit</option>
          <option value="all">Require approval for every refund</option>
        </select></label>
        {mode === 'limit' && <label>Automatic draft limit (₹)
          <input value={amount} inputMode="decimal" pattern="[0-9]+([.][0-9]{1,2})?" required
            disabled={busy || loading} onChange={event => setAmount(event.target.value)} />
          <small className="muted">Enter an amount from ₹0.01 to {inr.format(history.maximum_automatic_limit_paise / 100)}.</small>
        </label>}
        <label>Reason for change<input value={note} maxLength={280} required disabled={busy || loading}
          onChange={event => setNote(event.target.value)} /></label>
        <p className="panel-description">New proposals use the version you publish. Existing requests keep their original version.</p>
        <button className="primary" disabled={invalid || proposedLimit === policy.automatic_limit_paise ||
          !note.trim() || busy || loading}>Publish policy version</button>
      </form>
      <h3>Version history</h3>
      <ol className="policy-history">
        {history.versions.map(version => <li key={version.version}>
          <div><strong>Version {version.version}{version.version === policy.version ? ' · Active' : ''}</strong>
            {version.published_at && <time dateTime={version.published_at}>{new Date(version.published_at).toLocaleString()}</time>}
            <p>{describeLimit(version.automatic_limit_paise)}</p>
            <p className="muted">{version.change_note}</p>
          </div>
          {version.automatic_limit_paise !== policy.automatic_limit_paise &&
            <button className="secondary" type="button" disabled={busy || loading}
              onClick={() => useLimit(version)}>Use version {version.version} rule</button>}
        </li>)}
      </ol>
      {history.has_more && <button className="secondary" type="button" disabled={busy || loading}
        onClick={() => void earlier()}>Load earlier versions</button>}
    </>}
  </details>
}
