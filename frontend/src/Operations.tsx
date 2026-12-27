import { useCallback, useEffect, useState } from 'react'
import { api, type EvaluationReport, type WorkspaceTrace } from './api'

const label = (value: string) => value.replaceAll('_', ' ').replaceAll('.', ' · ')
const time = (value: string) => new Date(value).toLocaleString()
const ms = (value: number) => `${value.toLocaleString(undefined, { maximumFractionDigits: 1 })} ms`
const message = (err: unknown) => err instanceof Error ? err.message : 'Unable to load workspace data.'

export function TraceInspector() {
  const [traces, setTraces] = useState<WorkspaceTrace[]>([])
  const [selected, setSelected] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const load = useCallback(async () => {
    setBusy(true); setError('')
    try {
      const data = await api.traces()
      setTraces(data.traces)
      setSelected(current => data.traces.some(t => t.id === current) ? current : data.traces[0]?.id ?? '')
    } catch (err) { setError(message(err)) } finally { setBusy(false) }
  }, [])
  useEffect(() => { void load() }, [load])
  const trace = traces.find(item => item.id === selected)
  const scale = Math.max(trace?.duration_ms ?? 0, 1)

  return <section id="traces" className="knowledge-section operations-panel" aria-labelledby="trace-title">
    <div className="panel-top"><span className="small-square" /> Observability</div>
    <div className="operations-heading"><div><h2 id="trace-title">Trace inspector</h2>
      <p className="panel-description">Explore recent knowledge queries and tool runs by span and duration.</p></div>
      <button type="button" className="secondary" disabled={busy} onClick={() => void load()}>Refresh traces</button></div>
    {error && <p className="error" role="alert">{error}</p>}
    {busy && <p role="status" className="panel-description">Loading traces…</p>}
    {!busy && !error && !traces.length && <p className="operations-empty">No recent traces. Run a knowledge query or tool, then refresh.</p>}
    {!!traces.length && <div className="trace-layout">
      <div className="trace-list" aria-label="Recent traces">{traces.map(item =>
        <button key={item.id} type="button" aria-pressed={selected === item.id} onClick={() => setSelected(item.id)}>
          <strong>{label(item.operation)}</strong><small>{time(item.created_at)}</small>
          <span>{ms(item.duration_ms)} · {item.outcome}</span>
        </button>)}</div>
      {trace && <div className="trace-detail min-w-0"><div className="trace-caption"><strong>Span timeline</strong>
        <span className="mono">{trace.id.slice(0, 12)}</span></div>
        {trace.spans.map(span => <div className="trace-span" key={span.span_id}>
          <div><span>{label(span.name)}</span><small>{ms(span.duration_ms)}</small></div>
          <div className="trace-track" aria-hidden="true"><i style={{
            marginLeft: `${Math.min(100, span.offset_ms / scale * 100)}%`,
            width: `${Math.min(100 - Math.min(100, span.offset_ms / scale * 100), Math.max(1, span.duration_ms / scale * 100))}%`,
          }} /></div>
          {Object.keys(span.attributes).length > 0 && <dl className="span-attributes">
            {Object.entries(span.attributes).map(([key, value]) => <div key={key}><dt>{label(key)}</dt><dd>{String(value)}</dd></div>)}
          </dl>}
        </div>)}
      </div>}
    </div>}
  </section>
}

export function EvaluationPanel() {
  const [report, setReport] = useState<EvaluationReport | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    api.evaluation().then(data => { if (live) setReport(data.report) })
      .catch(err => { if (live) setError(message(err)) })
    return () => { live = false }
  }, [])
  async function run() {
    setBusy(true); setError('')
    try { setReport((await api.runEvaluation()).report) }
    catch (err) { setError(message(err)) } finally { setBusy(false) }
  }
  return <section id="evaluations" className="knowledge-section operations-panel" aria-labelledby="eval-title">
    <div className="panel-top"><span className="small-square" /> Quality</div>
    <div className="operations-heading"><div><h2 id="eval-title">Evaluation results</h2>
      <p className="panel-description">Run the deterministic functional suite and inspect its latest results.</p></div>
      <button type="button" className="primary" disabled={busy} onClick={() => void run()}>{busy ? 'Running…' : 'Run evaluations'}</button></div>
    {error && <p className="error" role="alert">{error}</p>}
    {busy && <p className="panel-description" role="status">Evaluating the suite…</p>}
    {!report && !busy && !error && <p className="operations-empty">No report yet. Run the suite to see category results.</p>}
    {report && <>
      <div className="eval-summary"><strong>{report.passed ? 'Passed' : 'Failed'}</strong>
        <span>{report.cases} cases · Suite {report.suite_version}</span><small>{time(report.created_at)} · {ms(report.duration_ms)}</small></div>
      <div className="eval-grid">{Object.entries(report.categories).map(([name, category]) =>
        <article key={name}><strong>{label(name)}</strong><span>{category.passed} / {category.cases}</span>
          <div className="trace-track" aria-hidden="true"><i style={{ width: `${category.accuracy * 100}%` }} /></div></article>)}
      </div>
      {!report.passed && <div className="eval-failures"><h3>Failed cases</h3>
        <ul>{report.results.filter(item => !item.passed).map(item => <li key={item.id}>{item.id} · {label(item.category)}</li>)}</ul></div>}
    </>}
  </section>
}
