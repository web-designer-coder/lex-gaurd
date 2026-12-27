import { useState, type FormEvent } from 'react'
import { api } from './api'

export function AcceptInvitation() {
  const [token] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get('invite') ?? '')
  const [joined, setJoined] = useState<{ tenant: string; email: string }>()
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function accept(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      setJoined(await api.acceptWorkspaceInvitation({ token, display_name: name.trim(), password }))
      setPassword('')
      window.history.replaceState(null, '', '/join')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to accept the invitation.')
    } finally {
      setBusy(false)
    }
  }

  return <main className="login-page">
    <section className="login-panel" aria-labelledby="invite-title">
      <h1 id="invite-title">{joined ? 'Your account is ready' : 'Join your workspace'}</h1>
      {joined ? <>
        <dl><div><dt>Workspace code</dt><dd>{joined.tenant}</dd></div>
          <div><dt>Email</dt><dd>{joined.email}</dd></div></dl>
        <a className="public-primary" href="/login">Continue to sign in <span aria-hidden="true">↗</span></a>
      </> : !/^[A-Za-z0-9_-]{43}$/.test(token) ? (
        <p role="alert">Open the complete invitation link from your workspace administrator.</p>
      ) : <form onSubmit={accept}>
        <label>Display name<input autoComplete="name" required maxLength={160} value={name}
          onChange={event => setName(event.target.value)} /></label>
        <label>Choose a password<input type="password" autoComplete="new-password" required minLength={12}
          maxLength={1024} value={password} onChange={event => setPassword(event.target.value)}
          aria-describedby="invite-password-help" /></label>
        <p id="invite-password-help" className="muted">Use at least 12 characters.</p>
        {error && <div className="error" role="alert">{error}</div>}
        <button className="primary" disabled={busy || !name.trim()}>{busy ? 'Creating account…' : 'Accept invitation'}</button>
      </form>}
    </section>
  </main>
}
