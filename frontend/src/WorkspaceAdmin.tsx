import { useEffect, useState, type FormEvent } from 'react'
import {
  api, type DocumentAccess, type WorkspaceDocument, type WorkspaceMember, type WorkspaceMemberAccess,
} from './api'

const PAGE_SIZE = 25
const roleLabels: Record<string, string> = {
  support_agent: 'Support agent',
  billing_lead: 'Billing lead',
  knowledge_admin: 'Knowledge administrator',
  admin: 'Administrator',
}
const roleName = (role: string) => roleLabels[role] || role
const lineEntries = (value: string) => [...new Set(value.split('\n').map(item => item.trim()).filter(Boolean))]
const message = (err: unknown) => err instanceof Error ? err.message : 'The request could not be completed.'

function useAdminList<T>(load: (offset: number) => Promise<T>) {
  const [offset, setOffset] = useState(0)
  const [revision, setRevision] = useState(0)
  const [page, setPage] = useState<T>()
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    setPage(undefined)
    setError('')
    load(offset).then(result => { if (active) setPage(result) })
      .catch(err => { if (active) setError(message(err)) })
    return () => { active = false }
  }, [offset, revision, load])
  return { page, offset, setOffset, error, refresh: () => setRevision(value => value + 1) }
}

function Pagination({ offset, hasMore, change }: {
  offset: number; hasMore: boolean; change: (offset: number) => void
}) {
  if (!offset && !hasMore) return null
  return <div className="admin-actions">
    <button type="button" className="secondary" disabled={offset === 0}
      onClick={() => change(offset - PAGE_SIZE)}>Previous</button>
    <button type="button" className="secondary" disabled={!hasMore}
      onClick={() => change(offset + PAGE_SIZE)}>Next</button>
  </div>
}

function Roles({ roles, value, change, disabled, lockedRole }: {
  roles: string[]; value: string[]; change: (roles: string[]) => void; disabled?: boolean; lockedRole?: string
}) {
  return <fieldset className="admin-roles" disabled={disabled}>
    <legend>Roles</legend>
    {roles.map(role => <label className="check" key={role}>
      <input type="checkbox" checked={value.includes(role)} disabled={role === lockedRole} onChange={event => change(
        event.target.checked ? [...value, role] : value.filter(existing => existing !== role),
      )} /> {roleName(role)}
    </label>)}
  </fieldset>
}

function MemberEditor({ member, roles, currentUserId, onSave }: {
  member: WorkspaceMember; roles: string[]; currentUserId: string;
  onSave: (member: WorkspaceMember) => void
}) {
  const [access, setAccess] = useState<WorkspaceMemberAccess>(member)
  const [groups, setGroups] = useState(member.groups.join('\n'))
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<{ error: boolean; text: string }>()
  const self = member.id === currentUserId
  const dirty = access.active !== member.active || groups !== member.groups.join('\n') ||
    access.roles.length !== member.roles.length || access.roles.some(role => !member.roles.includes(role))

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setFeedback(undefined)
    try {
      const updated = await api.updateWorkspaceMember(member.id, {
        active: access.active, roles: access.roles, groups: lineEntries(groups),
      })
      setAccess(updated)
      setGroups(updated.groups.join('\n'))
      onSave(updated)
      setFeedback({ error: false, text: 'Member access saved.' })
    } catch (err) {
      setFeedback({ error: true, text: message(err) })
    } finally { setBusy(false) }
  }

  return <details className="admin-record">
    <summary><strong>{member.display_name}</strong><span>{member.email}</span>
      <span>{member.active ? member.roles.map(roleName).join(', ') || 'No roles' : 'Inactive'}</span>
    </summary>
    <form onSubmit={save}>
      <Roles roles={[...new Set([...roles, ...member.roles])]} value={access.roles} disabled={busy}
        lockedRole={self ? 'admin' : undefined} change={next => setAccess({ ...access, roles: next })} />
      <label>Groups <span className="muted">(one per line)</span>
        <textarea rows={2} value={groups} disabled={busy} onChange={event => setGroups(event.target.value)} /></label>
      {!self && <label className="check"><input type="checkbox" checked={access.active} disabled={busy}
        onChange={event => setAccess({ ...access, active: event.target.checked })} /> Active member</label>}
      {feedback && <div className={feedback.error ? 'error' : 'notice'} role={feedback.error ? 'alert' : 'status'}>{feedback.text}</div>}
      <button className="secondary" disabled={busy || !dirty}>{busy ? 'Saving…' : 'Save member access'}</button>
    </form>
  </details>
}

function Members({ userId, onSelfUpdate }: { userId: string; onSelfUpdate: (member: WorkspaceMember) => void }) {
  const list = useAdminList(api.workspaceMembers)
  const memberPage = list.page
  const invites = useAdminList(api.workspaceInvitations)
  const [updatedMembers, setUpdatedMembers] = useState<Record<string, WorkspaceMember>>({})
  const [email, setEmail] = useState('')
  const [roles, setRoles] = useState<string[]>([])
  const [groups, setGroups] = useState('')
  const [invitationLink, setInvitationLink] = useState('')
  const [expiresAt, setExpiresAt] = useState('')
  const [action, setAction] = useState('')
  const [feedback, setFeedback] = useState<{ error: boolean; text: string }>()

  async function invite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setAction('invite')
    setFeedback(undefined)
    try {
      const created = await api.inviteWorkspaceMember({ email, roles, groups: lineEntries(groups) })
      setInvitationLink(`${window.location.origin}/join#invite=${created.token}`)
      setExpiresAt(new Date(created.expires_at).toLocaleString())
      setEmail('')
      setRoles([])
      setGroups('')
      invites.setOffset(0)
      invites.refresh()
      list.refresh()
    } catch (err) {
      setFeedback({ error: true, text: message(err) })
    } finally { setAction('') }
  }

  async function revoke(id: string) {
    setAction(id)
    setFeedback(undefined)
    try {
      await api.revokeWorkspaceInvitation(id)
      setInvitationLink('')
      invites.refresh()
      setFeedback({ error: false, text: 'Invitation revoked.' })
    } catch (err) {
      setFeedback({ error: true, text: message(err) })
    } finally { setAction('') }
  }

  return <>
    <p className="muted">Billing leads and administrators can review refund requests from other members.</p>
    <button type="button" className="secondary" onClick={() => {
      setUpdatedMembers({})
      list.refresh()
      invites.refresh()
    }}>Refresh members and invitations</button>
    {list.error && <div className="error" role="alert">{list.error}</div>}
    {!list.error && !list.page && <p role="status">Loading members…</p>}
    {memberPage && memberPage.members.map(row => <MemberEditor member={updatedMembers[row.id] ?? row} key={row.id}
      roles={memberPage.roles} currentUserId={userId} onSave={member => {
        setUpdatedMembers(previous => ({ ...previous, [member.id]: member }))
        if (member.id === userId) onSelfUpdate(member)
      }} />)}
    {list.page && <Pagination offset={list.offset} hasMore={list.page.has_more} change={list.setOffset} />}
    <details className="admin-record">
      <summary><strong>Invite a member</strong></summary>
      {list.page && <form onSubmit={invite}>
        <label>Email address<input type="email" value={email} required maxLength={320}
          onChange={event => setEmail(event.target.value)} /></label>
        <Roles roles={list.page.roles} value={roles} change={setRoles} disabled={action === 'invite'} />
        <label>Groups <span className="muted">(one per line)</span>
          <textarea rows={2} value={groups} onChange={event => setGroups(event.target.value)} /></label>
        <button className="primary" disabled={!!action}>{action === 'invite' ? 'Creating…' : 'Create invitation link'}</button>
      </form>}
      {invitationLink && <div className="admin-invite-link">
        <label>One-time invitation link
          <input readOnly value={invitationLink} onFocus={event => event.currentTarget.select()} /></label>
        <p className="muted">Share privately with the intended recipient. Expires {expiresAt}.</p>
        <button type="button" className="secondary" onClick={async () => {
          try {
            await navigator.clipboard.writeText(invitationLink)
            setFeedback({ error: false, text: 'Invitation link copied.' })
          } catch {
            setFeedback({ error: true, text: 'Select the invitation link and copy it manually.' })
          }
        }}>Copy link</button>
      </div>}
    </details>
    {feedback && <div className={feedback.error ? 'error' : 'notice'} role={feedback.error ? 'alert' : 'status'}>{feedback.text}</div>}
    <h3>Pending invitations</h3>
    {invites.error && <div className="error" role="alert">{invites.error}</div>}
    {!invites.error && !invites.page && <p role="status">Loading invitations…</p>}
    {invites.page?.invitations.length === 0 && <p className="muted">No pending invitations on this page.</p>}
    {invites.page?.invitations.map(row => <div className="admin-invitation" key={row.id}>
      <div><strong>{row.email}</strong><p className="muted">Expires {new Date(row.expires_at).toLocaleString()}</p></div>
      <button type="button" className="secondary" disabled={!!action} onClick={() => void revoke(row.id)}
        aria-label={`Revoke invitation for ${row.email}`}>Revoke</button>
    </div>)}
    {invites.page && <Pagination offset={invites.offset} hasMore={invites.page.has_more} change={invites.setOffset} />}
  </>
}

function DocumentEditor({ document, onRemoved }: { document: WorkspaceDocument; onRemoved: () => void }) {
  const [access, setAccess] = useState<DocumentAccess>(document)
  const [roles, setRoles] = useState(document.allowed_roles.join('\n'))
  const [groups, setGroups] = useState(document.allowed_groups.join('\n'))
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<{ error: boolean; text: string }>()

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setFeedback(undefined)
    try {
      const updated = await api.updateDocumentAccess(document.id, {
        tenant_wide: access.tenant_wide,
        allowed_roles: access.tenant_wide ? [] : lineEntries(roles),
        allowed_groups: access.tenant_wide ? [] : lineEntries(groups),
      })
      setAccess(updated)
      setRoles(updated.allowed_roles.join('\n'))
      setGroups(updated.allowed_groups.join('\n'))
      setFeedback({ error: false, text: 'Document access saved.' })
    } catch (err) {
      setFeedback({ error: true, text: message(err) })
    } finally { setBusy(false) }
  }

  return <details className="admin-record">
    <summary><strong>{document.title}</strong>
      <span>Version {document.version} · {document.sensitivity_label}</span>
      <span>{access.tenant_wide ? 'Workspace-wide' : 'Selected roles or groups'}</span>
    </summary>
    <form onSubmit={save}>
      {document.sensitivity_label !== 'restricted' && <label className="check">
        <input type="checkbox" checked={access.tenant_wide} disabled={busy}
          onChange={event => setAccess({ ...access, tenant_wide: event.target.checked })} /> Everyone in this workspace
      </label>}
      {!access.tenant_wide && <>
        <p className="muted">A member can read this document when any selected role or group matches.</p>
        <div className="form-grid">
          <label>Allowed role IDs <span className="muted">(one per line)</span>
            <textarea rows={2} value={roles} disabled={busy} onChange={event => setRoles(event.target.value)}
              placeholder="support_agent" /></label>
          <label>Allowed groups <span className="muted">(one per line)</span>
            <textarea rows={2} value={groups} disabled={busy} onChange={event => setGroups(event.target.value)} /></label>
        </div>
      </>}
      {feedback && <div className={feedback.error ? 'error' : 'notice'} role={feedback.error ? 'alert' : 'status'}>{feedback.text}</div>}
      <button className="secondary" disabled={busy || (!access.tenant_wide && !lineEntries(roles).length && !lineEntries(groups).length)}>
        {busy ? 'Saving…' : 'Save document access'}
      </button>
    </form>
    <button type="button" className="secondary" disabled={busy} onClick={async () => {
      if (!window.confirm(`Remove all versions of “${document.title}” and their indexed content?`)) return
      setBusy(true)
      setFeedback(undefined)
      try { await api.removeDocument(document.id); onRemoved() }
      catch (err) { setFeedback({ error: true, text: message(err) }); setBusy(false) }
    }}>Remove document</button>
  </details>
}

function Documents() {
  const list = useAdminList(api.workspaceDocuments)
  return <>
    {list.error && <div className="error" role="alert">{list.error}</div>}
    {!list.error && !list.page && <p role="status">Loading documents…</p>}
    {list.page?.documents.length === 0 && <p className="muted">No current documents on this page.</p>}
    {list.page?.documents.map(document => <DocumentEditor key={document.id} document={document} onRemoved={list.refresh} />)}
    {list.page && <Pagination offset={list.offset} hasMore={list.page.has_more} change={list.setOffset} />}
  </>
}

export function WorkspaceAdmin({ userId, admin, onSelfUpdate }: {
  userId: string; admin: boolean; onSelfUpdate: (member: WorkspaceMember) => void
}) {
  const [section, setSection] = useState<'members' | 'documents'>(admin ? 'members' : 'documents')
  return <section id="administration" className="knowledge-section workspace-admin" aria-labelledby="admin-title">
    <h2 id="admin-title">Workspace administration</h2>
    {admin && <div className="admin-actions" aria-label="Administration views" role="group">
      <button type="button" className={section === 'members' ? 'primary' : 'secondary'}
        aria-pressed={section === 'members'} onClick={() => setSection('members')}>Members & invitations</button>
      <button type="button" className={section === 'documents' ? 'primary' : 'secondary'}
        aria-pressed={section === 'documents'} onClick={() => setSection('documents')}>Document access</button>
    </div>}
    {admin && section === 'members' ? <Members userId={userId} onSelfUpdate={onSelfUpdate} /> : <Documents />}
  </section>
}
