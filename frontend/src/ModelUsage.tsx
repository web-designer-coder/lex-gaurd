import { useState } from 'react'
import { api, type ModelConfig, type ModelMetrics, type ModelUsage } from './api'

const dollars = new Intl.NumberFormat('en-US', {
  style: 'currency', currency: 'USD', maximumFractionDigits: 6,
})
const month = new Intl.DateTimeFormat(undefined, { month: 'long', year: 'numeric', timeZone: 'UTC' })
const latency = (value: number | null) => value === null ? 'No samples' : `${Math.round(value)} ms`

export function ModelUsagePanel() {
  const [usage, setUsage] = useState<ModelUsage | null>(null)
  const [metrics, setMetrics] = useState<ModelMetrics | null>(null)
  const [config, setConfig] = useState<ModelConfig | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function load() {
    setBusy(true)
    setError('')
    try {
      const [spending, measurements, configuration] = await Promise.all([api.modelUsage(), api.modelMetrics(), api.modelConfig()])
      setUsage(spending)
      setMetrics(measurements)
      setConfig(configuration)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load model usage.')
    } finally {
      setBusy(false)
    }
  }

  return <details open id="models" className="identity-panel session-details" onToggle={event => {
    if (event.currentTarget.open && !busy) void load()
  }}>
    <summary>Model spending &amp; performance</summary>
    {busy && <p className="panel-description" role="status">Loading model spending…</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {config && <div className="panel-description">
      <p>{config.hosted_enabled ? 'Hosted model routing configured' : 'Local answers active'}</p>
      {config.routes.length > 0 && <ol>{config.routes.map(route => <li key={route}>{route}</li>)}</ol>}
      <p>Model connection results appear in gateway activity after a request.</p>
    </div>}
    {usage && <>
      <p className="panel-description">{month.format(new Date(usage.month))} · UTC billing period</p>
      <dl>
        <div><dt>Monthly limit</dt><dd>{dollars.format(usage.budget_microusd / 1_000_000)}</dd></div>
        <div><dt>Estimated spend</dt><dd>{dollars.format(usage.spent_microusd / 1_000_000)}</dd></div>
        <div><dt>Reserved for unsettled requests</dt><dd>{dollars.format(usage.held_microusd / 1_000_000)}</dd></div>
      </dl>
    </>}
    {metrics && <>
      <p className="panel-description">Gateway activity · last {metrics.window_hours} hours</p>
      <dl>
        <div><dt>Attempt p95</dt><dd>{latency(metrics.attempt_p95_ms)}</dd></div>
        <div><dt>Time to first token p95</dt><dd>{latency(metrics.ttft_p95_ms)}</dd></div>
        {Object.entries(metrics.outcomes).map(([outcome, count]) =>
          <div key={outcome}><dt>{outcome.replaceAll('_', ' ')}</dt><dd>{count}</dd></div>)}
        {metrics.models.map(({ model, attempts }) =>
          <div key={model}><dt>{model}</dt><dd>{attempts} attempts</dd></div>)}
      </dl>
      {!Object.keys(metrics.outcomes).length && <p className="panel-description">No gateway activity in this period.</p>}
    </>}
    <button className="secondary key-button" type="button" disabled={busy} onClick={() => void load()}>Refresh model metrics</button>
  </details>
}
