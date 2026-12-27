import React, { lazy, Suspense, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/space-grotesk'
import '@fontsource/instrument-serif/400.css'
import '@fontsource/instrument-serif/400-italic.css'
import { api, ApiError, type Workspace, type WorkspaceMember } from './api'
import { AcceptInvitation } from './AcceptInvitation'
import { CreateWorkspace } from './CreateWorkspace'
import { RefundPolicyPanel } from './RefundPolicy'
import { Approvals } from './Approvals'
import { Knowledge } from './Knowledge'
import { ModelUsagePanel } from './ModelUsage'
import { EvaluationPanel, TraceInspector } from './Operations'
import { ToolConsole } from './ToolConsole'
import { ShopifyPanel } from './Shopify'
import { WorkspaceAdmin } from './WorkspaceAdmin'
import { LandingPage, LoginPage, Mark, PublicHeader } from './PublicPages'
import './styles.css'
import { WorkspaceSections } from './WorkspaceSections'
import './workspace.css'

const WaveField = lazy(() => import('./WaveField').then(module => ({ default: module.WaveField })))

function WorkspaceView({ workspace, onSelfUpdate }: {
  workspace: Workspace; onSelfUpdate: (member: WorkspaceMember) => void
}) {
  const admin = workspace.user.roles.includes('admin')
  const canManageKnowledge = admin || workspace.user.roles.includes('knowledge_admin')
  const [approvalRevision, setApprovalRevision] = useState(0)
  const [error, setError] = useState(''), [busy, setBusy] = useState(false)
  const [health, setHealth] = useState<'checking' | 'ready' | 'offline'>('checking')
  useEffect(() => {
    let live = true
    const check = () => api.ready().then(() => { if (live) setHealth('ready') }).catch(() => { if (live) setHealth('offline') })
    void check(); const timer = window.setInterval(check, 30000)
    return () => { live = false; window.clearInterval(timer) }
  }, [])
  async function logout() {
    setBusy(true); setError('')
    try { await api.logout(); window.location.assign('/') }
    catch (err) { setError(err instanceof Error ? err.message : 'Sign out failed.'); setBusy(false) }
  }
  return <>
    <header className="topbar workspace-header">
      <a className="brand" href="/"><Mark /><span>LexGuard</span></a>
      <div className="tenant-name"><h1>{workspace.tenant.name}</h1></div>
      <div className="workspace-account">
      <span className={`status ${health}`}><i />{health === 'ready' ? 'Services ready' : health === 'checking' ? 'Checking services' : 'Services unavailable'}</span>
      <button className="secondary" onClick={logout} disabled={busy}>{busy ? 'Signing out…' : 'Sign out'}</button>
      </div>
    </header>
    <main className="workspace">
      {error && <div className="error" role="alert">{error}</div>}
      <WorkspaceSections panels={{
        knowledge: <Knowledge canIngest={canManageKnowledge} />,
        tools: <ToolConsole canAudit={admin} onApprovalChange={() => setApprovalRevision(value => value + 1)} />,
        approvals: <Approvals key={approvalRevision} userId={workspace.user.id} />,
        shopify: <ShopifyPanel onApprovalChange={() => setApprovalRevision(value => value + 1)} />,
        'refund-policy': <RefundPolicyPanel admin={admin} />,
        administration: canManageKnowledge && <WorkspaceAdmin admin={admin} userId={workspace.user.id} onSelfUpdate={onSelfUpdate} />,
        models: admin && <ModelUsagePanel />,
        traces: admin && <TraceInspector />,
        evaluations: admin && <EvaluationPanel />,
        session: <section id="session" className="identity-panel"><h2>Current session</h2>
        <dl><div><dt>Account</dt><dd>{workspace.user.display_name}</dd></div>
          <div><dt>Email</dt><dd>{workspace.user.email}</dd></div>
          <div><dt>Roles</dt><dd>{workspace.user.roles.join(', ') || 'None assigned'}</dd></div>
          <div><dt>Groups</dt><dd>{workspace.user.groups.join(', ') || 'None assigned'}</dd></div>
          <div><dt>Workspace ID</dt><dd className="mono">{workspace.tenant.id}</dd></div></dl>
        </section>,
      }} />
    </main>
  </>
}

function App() {
  const path = window.location.pathname.replace(/\/+$/, '') || '/'
  const page = ['/login', '/register', '/workspace', '/join'].includes(path) ? path.slice(1) : 'landing'
  const publicPage = page === 'landing' ? 'landing' : 'login'
  const [workspace, setWorkspace] = useState<Workspace | null>(null)
  const [loading, setLoading] = useState(true), [sessionError, setSessionError] = useState('')
  const [ssoEnabled, setSsoEnabled] = useState(false)
  useEffect(() => {
    let live = true
    api.me().then(data => { if (live) setWorkspace(data) }).catch(err => {
      if (live && !(err instanceof ApiError && err.status === 401)) setSessionError('Unable to restore your session. Check the workspace service and try again.')
    }).finally(() => { if (live) setLoading(false) })
    api.config().then(data => { if (live) setSsoEnabled(data.sso_enabled) }).catch(() => {})
    return () => { live = false }
  }, [])
  useEffect(() => {
    if (!loading && page === 'workspace' && !workspace && !sessionError) window.location.replace('/login')
  }, [loading, page, workspace, sessionError])
  useEffect(() => { document.title = 'LexGuard' }, [])
  return <>
    {page === 'workspace' && workspace ? <WorkspaceView workspace={workspace}
      onSelfUpdate={({ roles, groups }) => setWorkspace(current => current && ({
        ...current, user: { ...current.user, roles, groups },
      }))} /> :
      page === 'workspace' ? <main className="loading" role="status">{sessionError || 'Restoring workspace session…'}</main> :
        <>
          <PublicHeader page={publicPage} signedIn={!!workspace} />
          <div className={`public-scene scene-${publicPage}`}>
            <Suspense fallback={<div className="ambient-field" />}><WaveField variant={publicPage} /></Suspense>
            <div className="scene-wash" aria-hidden="true" />
            {sessionError && <div className="session-error" role="alert">{sessionError}</div>}
            {page === 'register' ? <CreateWorkspace /> : page === 'join' ? <AcceptInvitation /> :
              page === 'login' ? <LoginPage ssoEnabled={ssoEnabled} /> : <LandingPage signedIn={!!workspace} />}
          </div>
        </>}
    <footer className="footer"><a href="/">LexGuard</a><span>Enterprise AI operations</span></footer>
  </>
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><App /></React.StrictMode>)
