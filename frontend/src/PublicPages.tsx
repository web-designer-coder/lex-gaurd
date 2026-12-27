import { useRef, useState, type FormEvent } from 'react'
import { api } from './api'

export function Mark() {
  return <img className="mark" src="/lexguard-mark.png" alt="" width="40" height="40" />
}

function LoginIcon() {
  return <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M13 5h5a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2h-5M3 12h12m-4-4 4 4-4 4" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" /></svg>
}

function BackIcon() {
  return <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M20 12H4m6-6-6 6 6 6"
    stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" /></svg>
}

export function PublicHeader({ page, signedIn }: { page: 'landing' | 'login'; signedIn: boolean }) {
  const [expanded, setExpanded] = useState(false)
  const menuButton = useRef<HTMLButtonElement>(null)
  return <header className="topbar public-header" onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) setExpanded(false)
  }} onKeyDown={event => {
    if (expanded && event.key === 'Escape') {
      setExpanded(false)
      menuButton.current?.focus()
    }
  }}>
    <a className="brand" href="/" aria-label="LexGuard home"><Mark /><span>LexGuard</span></a>
    {page === 'landing' && <>
      <button ref={menuButton} type="button" className="menu-toggle" aria-expanded={expanded}
        aria-controls="sections" aria-label="Menu" onClick={() => setExpanded(!expanded)}>
        <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true">
          <path d={expanded ? 'M4 4L18 18M18 4L4 18' : 'M2 8H20M2 14H20'} stroke="currentColor" strokeWidth="1.6" />
        </svg>
      </button>
      <nav id="sections" className="public-nav" aria-label="Main navigation" onClick={() => setExpanded(false)}>
        <a href="#platform">Platform</a><a href="#workflow">Workflow</a><a href="#security">Security</a>
      </nav>
    </>}
    {page === 'login' ? <a className="nav-login" href="/"><BackIcon />Overview</a> :
      <a className="nav-login" href={signedIn ? '/workspace' : '/login'}><LoginIcon />{signedIn ? 'Workspace' : 'Login'}</a>}
  </header>
}

function Arrow() {
  return <span aria-hidden="true" className="arrow">↗</span>
}

function FieldDiagram({ kind }: { kind: 'knowledge' | 'tools' | 'audit' }) {
  return <svg className={`feature-diagram diagram-${kind}`} viewBox="0 0 320 118" fill="none" aria-hidden="true">
    {kind === 'knowledge' && Array.from({ length: 12 }, (_, i) =>
      <path key={i} d={`M${22 + i * 7} 98 Q ${70 + i * 6} ${18 - i * 0.5} ${158 + i * 5} ${52 + i * 2} T ${294 - i * 2} ${24 + i * 4}`} />)}
    {kind === 'tools' && Array.from({ length: 11 }, (_, i) =>
      <path key={i} d={`M${20 + i * 5} ${91 - i * 3} L ${111 + i * 3} ${42 - i} L ${188 + i * 3} ${71 - i * 2} L ${290 - i} ${22 + i * 4}`} />)}
    {kind === 'audit' && Array.from({ length: 12 }, (_, i) =>
      <path key={i} d={`M${26 + i * 2} ${20 + i * 6} C 105 ${3 + i * 7}, 142 ${86 + i * 2}, 210 ${48 + i * 3} S 270 ${20 + i * 5}, 295 ${28 + i * 5}`} />)}
  </svg>
}

const capabilities = [
  { kind: 'knowledge', title: 'Find the policy', text: 'Ask a question in plain language. Open the cited passages to check the answer against the original document.' },
  { kind: 'tools', title: 'Work on a case', text: 'Look up an order, update a ticket or draft a refund. Each tool checks your permissions before it runs.' },
  { kind: 'audit', title: 'Review the record', text: 'Admins can check which tool ran, how long it took and whether the request succeeded or was denied.' },
] as const

const steps = [
  { label: 'Check the policy', title: 'Can this order be refunded?',
    text: 'The customer reported damage eight days after delivery. The agent checks the return window and who can approve the refund.',
    fields: [['Source', 'Refund policy · v1'], ['Return window', '30 days from delivery'], ['Above ₹1,000', 'Billing lead approval required']] },
  { label: 'Request approval', title: 'Send the proposed refund for review',
    text: 'The agent checks the order and submits the request. Because it exceeds ₹1,000, LexGuard pauses it for a reviewer in the same workspace.',
    fields: [['Order', 'order_104'], ['Amount', '₹4,500'], ['Reason', 'Item arrived damaged']] },
  { label: 'Verify the receipt', title: 'What if the connection drops?',
    text: 'A billing lead approves the request and LexGuard creates the draft. If the agent retries with the same key, LexGuard returns the existing draft receipt.',
    fields: [['Action', 'Draft refund'], ['Retry', 'Original receipt returned'], ['Drafts created', '1']] },
]

function WorkflowExample() {
  const [index, setIndex] = useState(0)
  const step = steps[index]
  return <section id="workflow" className="public-section workflow-section">
    <div className="section-layout">
      <div className="section-intro">
        <div className="public-kicker"><span className="kicker-line" /> Workflow example</div>
        <h2>A damaged order.<br /><em>What happens next?</em></h2>
        <div className="workflow-steps" role="group" aria-label="Refund example steps">
          {steps.map(({ label }, i) => <button key={label} type="button" aria-pressed={i === index} onClick={() => setIndex(i)}>
            <span className="mono">0{i + 1}</span>{label}<span aria-hidden="true">→</span>
          </button>)}
        </div>
      </div>
      <article className="example-sheet" aria-live="polite" aria-atomic="true">
        <div className="public-kicker">Sample case <span>{index + 1} / {steps.length}</span></div>
        <h3>{step.title}</h3>
        <p>{step.text}</p>
        <dl>{step.fields.map(([term, value]) => <div key={term}><dt>{term}</dt><dd>{value}</dd></div>)}</dl>
      </article>
    </div>
  </section>
}

export function LandingPage({ signedIn = false }: { signedIn?: boolean }) {
  return <main className="landing-page">
    <section className="landing-hero" aria-labelledby="landing-title">
      <div className="hero-inner">
        <div className="public-kicker"><span className="kicker-line" /> AI for support operations</div>
        <h1 id="landing-title">Cited answers.<br /><em>Auditable actions.</em></h1>
        <p>Search internal policies, check orders and draft refunds with the permissions your team already has.</p>
        <div className="hero-actions">
          <a className="public-primary" href="#platform">Explore the platform <span aria-hidden="true" className="arrow">↓</span></a>
          <a className="public-text-link" href="#workflow">See an example <span aria-hidden="true">→</span></a>
        </div>
      </div>
    </section>

    <section id="platform" className="public-section platform-section">
      <div className="section-intro"><div className="public-kicker"><span className="kicker-line" /> Platform</div>
        <h2>From question <em>to resolution.</em></h2>
      </div>
      <div className="capability-grid">{capabilities.map(item => <article className="capability-card" key={item.kind}>
        <FieldDiagram kind={item.kind} />
        <h3>{item.title}</h3><p>{item.text}</p>
      </article>)}</div>
    </section>

    <WorkflowExample />

    <section id="security" className="public-section security-section">
      <div className="section-layout">
        <div className="section-intro"><div className="public-kicker"><span className="kicker-line" /> Security</div>
          <h2>Who can <em>see what?</em></h2>
          <a className="public-primary" href={signedIn ? '/workspace' : '/login'}>Open workspace <Arrow /></a>
        </div>
        <div className="boundaries">
          <details open><summary>Which documents can appear in an answer?</summary>
            <p>LexGuard checks your workspace, roles and groups before ranking search results. Only permitted passages can contribute to the answer.</p></details>
          <details><summary>Can a search change an order?</summary>
            <p>Order lookups use a read-only database role. Changing a ticket or drafting a refund requires a separate tool call with its own permission check.</p></details>
          <details><summary>What happens when a tool request is denied?</summary>
            <p>LexGuard blocks the action and records the denial in the workspace audit log for an administrator to review.</p></details>
        </div>
      </div>
    </section>
  </main>
}

export function LoginPage({ ssoEnabled }: { ssoEnabled: boolean }) {
  const [tenant, setTenant] = useState(''), [email, setEmail] = useState(''), [password, setPassword] = useState('')
  const [error, setError] = useState(''), [busy, setBusy] = useState(false)
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError('')
    try {
      await api.login(tenant.trim().toLowerCase(), email.trim(), password)
      window.location.assign('/workspace')
    } catch (err) { setError(err instanceof Error ? err.message : 'Sign in failed.'); setBusy(false) }
  }
  return <main className="login-page">
    <section className="login-panel" aria-labelledby="login-title">
      <h1 id="login-title">Welcome <em>back.</em></h1>
      <p className="panel-description">Sign in to your LexGuard workspace.</p>
      <form onSubmit={submit}>
        <label>Workspace code<input value={tenant} onChange={e => setTenant(e.target.value)} placeholder="e.g. acme" autoComplete="organization" required maxLength={80} pattern="[a-z0-9-]+" /></label>
        <label>Email address<input value={email} onChange={e => setEmail(e.target.value)} placeholder="you@company.com" type="email" autoComplete="username" required /></label>
        <label>Password<input value={password} onChange={e => setPassword(e.target.value)} placeholder="Enter your password" type="password" autoComplete="current-password" required maxLength={1024} /></label>
        {error && <div className="error" role="alert">{error}</div>}
        <button className="public-primary" disabled={busy} type="submit">{busy ? 'Signing in…' : 'Sign in to workspace'} <Arrow /></button>
      </form>
      {ssoEnabled && <a className="sso-link" href="/api/auth/sso/start">Sign in with your identity provider ↗</a>}
      <a className="sso-link" href="/register">Create a workspace</a>
    </section>
  </main>
}
