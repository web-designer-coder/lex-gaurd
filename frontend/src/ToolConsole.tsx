import { useEffect, useState, type FormEvent } from 'react'
import { api, type AuditRecord, type ToolDefinition } from './api'

type Values = Record<string, string | number>

const toolErrors = new Map([
  ['amount_exceeds_order', 'The amount exceeds the order total. Check the amount in paise.'],
  ['not_found', 'No matching record was found in this workspace. Check the reference.'],
  ['idempotency_conflict', 'This key was used for a different request. Generate a new key for a new write.'],
  ['invalid_arguments', 'Check the required fields and their allowed values.'],
])

function initialValues(tool: ToolDefinition): Values {
  return Object.fromEntries(Object.entries(tool.schema.properties).map(([key, field]) => [key,
    key === 'idempotency_key' ? crypto.randomUUID() : field.default ?? (field.enum?.[0] ?? ''),
  ]))
}

export function ToolConsole({ canAudit, onApprovalChange }: { canAudit: boolean; onApprovalChange: () => void }) {
  const [tools, setTools] = useState<ToolDefinition[]>([]), [selected, setSelected] = useState('')
  const [values, setValues] = useState<Values>({}), [confirmed, setConfirmed] = useState(false)
  const [result, setResult] = useState(''), [error, setError] = useState(''), [busy, setBusy] = useState(false)
  const [pendingApproval, setPendingApproval] = useState(false)
  const [records, setRecords] = useState<AuditRecord[] | null>(null)
  const [auditError, setAuditError] = useState('')
  const tool = tools.find(item => item.name === selected)

  function changeInputs(next: Values) {
    setValues(next)
    setConfirmed(false)
    setResult('')
    setError('')
    setPendingApproval(false)
  }
  function choose(item: ToolDefinition) {
    setSelected(item.name)
    changeInputs(initialValues(item))
  }
  useEffect(() => {
    let live = true
    api.tools().then(data => { if (live) { setTools(data.tools); if (data.tools[0]) choose(data.tools[0]) } })
      .catch(err => { if (live) setError(err.message) })
    return () => { live = false }
  }, [])

  async function refreshAudit() {
    setAuditError('')
    try { setRecords((await api.audit()).records) }
    catch (err) { setAuditError(err instanceof Error ? err.message : 'Audit unavailable.') }
  }
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy || !tool || (tool.writes && !confirmed)) return
    setBusy(true); setError(''); setResult(''); setPendingApproval(false)
    const args = Object.fromEntries(Object.entries(values).map(([key, value]) => [key,
      tool.schema.properties[key]?.type === 'integer' ? Number(value) : value,
    ]))
    try {
      const { result: receipt } = await api.invoke(tool.name, args)
      const pending = typeof receipt === 'object' && receipt !== null &&
        'status' in receipt && receipt.status === 'pending_approval'
      setPendingApproval(pending)
      setResult(JSON.stringify(receipt, null, 2))
      setConfirmed(false)
      if (pending) onApprovalChange()
      if (canAudit && records !== null) void refreshAudit()
    } catch (err) {
      setError(err instanceof Error ? toolErrors.get(err.message) ?? err.message : 'Tool invocation failed.')
    }
    finally { setBusy(false) }
  }
  return <section id="tools" className="knowledge-section tool-console" aria-labelledby="tools-title">
    <div className="panel-top"><span className="small-square" /> Business tools</div>
    <h2 id="tools-title">Scoped tool console</h2>
    <p className="panel-description">Invoke the same tools exposed through MCP. Your workspace and permissions are applied by the server.</p>
    {!tools.length && !error && <p className="panel-description">No tools are currently available for this session.</p>}
    {tools.length > 0 && <form onSubmit={submit} className="knowledge-form">
      <label>Tool<select value={selected} disabled={busy} onChange={e => { const item = tools.find(t => t.name === e.target.value); if (item) choose(item) }}>
        {tools.map(item => <option key={item.name} value={item.name}>{item.name} · {item.writes ? 'write' : 'read'}</option>)}
      </select></label>
      {tool && Object.entries(tool.schema.properties).map(([key, field]) => <div key={key}><label>
        {key === 'amount_paise' ? 'Amount (paise, 100 paise = ₹1)' : key.replaceAll('_', ' ')}
        {field.enum ? <select disabled={busy} value={values[key] ?? ''} onChange={e => changeInputs({ ...values, [key]: e.target.value })}>
          {field.enum.map(option => <option key={option} value={option}>{option}</option>)}
        </select> : <input value={values[key] ?? ''} type={field.type === 'integer' ? 'number' : 'text'}
          min={field.minimum} max={field.maximum} required={tool.schema.required?.includes(key)}
          disabled={busy} onChange={e => changeInputs({ ...values, [key]: e.target.value })} />}
        </label>{key === 'idempotency_key' && <button type="button" disabled={busy} className="secondary key-button" onClick={() => {
          changeInputs({ ...values, [key]: crypto.randomUUID() })
        }}>Generate new key</button>}
      </div>)}
      {tool?.writes && <label className="check"><input type="checkbox" disabled={busy} checked={confirmed} onChange={e => setConfirmed(e.target.checked)} /> Confirm this write</label>}
      <button className="primary" disabled={busy || !!tool?.writes && !confirmed}>{busy ? 'Running…' : 'Run tool'}</button>
    </form>}
    {error && <div className="error" role="alert">{error}</div>}
    {pendingApproval && <p className="notice" role="status">
      Waiting for review. <a href="#approvals" onClick={onApprovalChange}>Open the approval inbox</a>
    </p>}
    {result && <pre className="tool-result" role="status">{result}</pre>}
    {canAudit && <details className="ingestion"><summary>Workspace audit log</summary>
      <button className="secondary key-button" type="button" onClick={() => void refreshAudit()}>Refresh records</button>
      {auditError && <div className="error" role="alert">{auditError}</div>}
      {records && (records.length ? <div className="audit-list">{records.map(record => <div key={record.id}>
        <span className="mono">{record.tool_name}</span><span>{record.outcome}</span>
        {record.approval_state && <span className={`approval-state ${record.approval_state}`}>{record.approval_state}</span>}
        {record.policy_version && <span>Policy v{record.policy_version}</span>}
        <small>{new Date(record.created_at).toLocaleString()} · {record.latency_ms} ms</small>
      </div>)}</div> : <p>No audit records yet.</p>)}
    </details>}
  </section>
}
