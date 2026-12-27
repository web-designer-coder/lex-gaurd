import { useEffect, useState, type FormEvent } from 'react'
import { api, ApiError, queryStream, type DocumentInput, type IngestionJob, type KnowledgeAnswer } from './api'

function message(error: unknown) {
  return error instanceof Error ? error.message : 'The request could not be completed.'
}

export function Knowledge({ canIngest }: { canIngest: boolean }) {
  const [question, setQuestion] = useState('')
  const [result, setResult] = useState<KnowledgeAnswer | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [stage, setStage] = useState('')
  async function ask(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(''); setResult(null); setStage('')
    try { setResult(await queryStream(question.trim(), setStage)) }
    catch (err) { setError(err instanceof ApiError && err.status === 401 ? 'Your session has expired. Sign in again.' : message(err)) }
    finally { setBusy(false) }
  }
  return <section id="knowledge" className="knowledge-section" aria-labelledby="knowledge-title">
    <div className="panel-top"><span className="small-square" /> Knowledge</div>
    <h2 id="knowledge-title">Ask company knowledge</h2>
    <p className="panel-description">Search the documents available to your roles and groups. Answers include source evidence.</p>
    <form onSubmit={ask} className="knowledge-form">
      <label>Question<textarea value={question} readOnly={busy} onChange={e => {
        setQuestion(e.target.value)
        setResult(null)
        setError('')
      }} required minLength={3}
        maxLength={2000} placeholder="Ask a question about your workspace policies…" rows={3} /></label>
      <button className="primary" disabled={busy} type="submit">{busy ? 'Searching authorized sources…' : 'Find answer'}<span aria-hidden="true">↗</span></button>
    </form>
    {error && <div className="error" role="alert">{error}</div>}
    {busy && <p role="status" className="panel-description">
      {stage === 'selecting' ? 'Checking the evidence for your answer…' : 'Searching sources you can access…'}
    </p>}
    {result && <div className="answer-panel" aria-live="polite">
      <div className="panel-top">{result.status === 'answered' ? 'Answer' : 'Evidence unavailable'} · {result.mode === 'extractive' ? 'Local excerpts' : 'Model-selected excerpts'}</div>
      <p className="answer-text">{result.answer}</p>
      {Object.entries(result.sources).map(([id, source]) => <details className="source" key={id}>
        <summary><span className="mono">{id}</span> {source.title} <small>v{source.version} · section {source.position + 1}</small></summary>
        <p>{source.content}</p>
      </details>)}
    </div>}
    {canIngest && <Ingestion />}
  </section>
}

function Ingestion() {
  const [key, setKey] = useState(''), [title, setTitle] = useState(''), [version, setVersion] = useState(1)
  const [label, setLabel] = useState<'internal' | 'restricted'>('internal')
  const [wide, setWide] = useState(false), [roles, setRoles] = useState(''), [groups, setGroups] = useState('')
  const [content, setContent] = useState(''), [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false), [notice, setNotice] = useState(''), [error, setError] = useState('')
  const [jobs, setJobs] = useState<IngestionJob[]>([])
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    let active = true
    const refresh = () => api.ingestionJobs().then(result => { if (active) setJobs(result.jobs) })
      .catch(err => { if (active) setError(message(err)) })
    void refresh()
    const timer = window.setInterval(refresh, 3000)
    return () => { active = false; window.clearInterval(timer) }
  }, [revision])
  const split = (value: string) => value.split(',').map(s => s.trim()).filter(Boolean)
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(''); setNotice('')
    const metadata: Omit<DocumentInput, 'content'> = {
      external_key: key.trim(), title: title.trim(), version, sensitivity_label: label,
      tenant_wide: wide, allowed_roles: wide ? [] : split(roles), allowed_groups: wide ? [] : split(groups),
    }
    try {
      const job = file ? await api.submitIngestionFile(metadata, file) : await api.submitIngestion({ ...metadata, content })
      setNotice(`${job.external_key} v${job.version} queued for indexing.`)
      setRevision(value => value + 1)
    } catch (err) { setError(message(err)) }
    finally { setBusy(false) }
  }
  return <details className="ingestion"><summary>Index a document</summary>
    <p className="panel-description">A new version replaces the previous version in search. Access applies to the whole document.</p>
    <form onSubmit={submit} className="knowledge-form">
      <div className="form-grid">
        <label>Document key<input value={key} onChange={e => setKey(e.target.value)} pattern="[a-zA-Z0-9_.-]+" required maxLength={160} /></label>
        <label>Version<input type="number" min={1} value={version} onChange={e => setVersion(Number(e.target.value))} required /></label>
      </div>
      <label>Title<input value={title} onChange={e => setTitle(e.target.value)} required maxLength={240} /></label>
      <label>Sensitivity<select value={label} onChange={e => { setLabel(e.target.value as typeof label); if (e.target.value === 'restricted') setWide(false) }}>
        <option value="internal">Internal</option><option value="restricted">Restricted</option></select></label>
      <label className="check"><input type="checkbox" checked={wide} disabled={label === 'restricted'} onChange={e => setWide(e.target.checked)} /> Entire workspace</label>
      {!wide && <div className="form-grid">
        <label>Allowed roles<input value={roles} onChange={e => setRoles(e.target.value)} placeholder="Comma-separated" /></label>
        <label>Allowed groups<input value={groups} onChange={e => setGroups(e.target.value)} placeholder="Comma-separated" /></label>
      </div>}
      <label>Text file or PDF (optional)<input type="file" accept=".txt,.md,.pdf" onChange={e => setFile(e.target.files?.[0] ?? null)} /></label>
      {!file && <label>Document text<textarea rows={5} value={content} onChange={e => setContent(e.target.value)} required maxLength={250000} /></label>}
      <button className="primary" disabled={busy} type="submit">{busy ? 'Submitting…' : 'Index document'}</button>
      {notice && <p className="notice" role="status">{notice}</p>}
      {error && <div className="error" role="alert">{error}</div>}
    </form>
    <h3>Recent indexing jobs</h3>
    {!jobs.length && <p className="panel-description">No indexing jobs yet.</p>}
    <ul className="approval-list">{jobs.map(job => <li className="approval-card" key={job.id}>
      <strong>{job.external_key} · v{job.version}</strong>
      <p role="status">{job.status === 'completed' && job.result
        ? `${job.result.unchanged ? 'unchanged' : 'indexed'} · ${job.result.chunks} chunks`
        : job.status}</p>
      {job.error && <p className="panel-description">{job.error}</p>}
      {job.status === 'failed' && <button type="button" className="secondary" disabled={busy}
        onClick={async () => {
          setBusy(true); setError('')
          try { await api.retryIngestion(job.id); setRevision(value => value + 1) }
          catch (err) { setError(message(err)) }
          finally { setBusy(false) }
        }}>Retry {job.external_key} v{job.version}</button>}
    </li>)}</ul>
  </details>
}
