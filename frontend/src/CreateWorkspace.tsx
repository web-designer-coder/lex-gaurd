import { useState, type FormEvent } from 'react'
import { api } from './api'

export function CreateWorkspace() {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const value = (key: string) => String(data.get(key) ?? '')
    setError('')
    setBusy(true)
    try {
      await api.register({
        company_name: value('company'), tenant: value('code'), display_name: value('name'),
        email: value('email'), password: value('password'),
      })
      window.location.assign('/workspace')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to create workspace.')
      setBusy(false)
    }
  }
  return <main className="login-page"><section className="login-panel" aria-labelledby="register-title">
    <h1 id="register-title">Create a <em>workspace.</em></h1>
    <p className="panel-description">You’ll be the first administrator and can invite your team.</p>
    <form onSubmit={submit}>
      <label>Company name<input name="company" autoComplete="organization" maxLength={160} required /></label>
      <label>Workspace code<input name="code" pattern="[a-z0-9]+(-[a-z0-9]+)*" maxLength={80}
        aria-describedby="code-help" required /></label>
      <small id="code-help">Choose a unique sign-in code using lowercase letters, numbers, or hyphens between words.</small>
      <label>Your name<input name="name" autoComplete="name" maxLength={160} required /></label>
      <label>Email address<input name="email" type="email" autoComplete="email" maxLength={320} required /></label>
      <label>Password (at least 12 characters)<input name="password" type="password" autoComplete="new-password"
        minLength={12} maxLength={1024} required /></label>
      {error && <p className="error" role="alert">{error}</p>}
      <button className="public-primary" disabled={busy}>{busy ? 'Creating workspace…' : 'Create workspace'}</button>
    </form>
    <a className="sso-link" href="/login">Sign in to an existing workspace</a>
  </section></main>
}
