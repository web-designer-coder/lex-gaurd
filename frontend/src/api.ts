export type Workspace = {
  user: { id: string; tenant_id: string; email: string; display_name: string; roles: string[]; groups: string[] }
  tenant: { id: string; name: string; slug: string }
}
export type WorkspaceMemberAccess = { roles: string[]; groups: string[]; active: boolean }
export type WorkspaceMember = WorkspaceMemberAccess & { id: string; display_name: string; email: string }
export type WorkspaceInvitation = {
  id: string; email: string; expires_at: string; roles: string[]; groups: string[]
}
export type DocumentAccess = { tenant_wide: boolean; allowed_roles: string[]; allowed_groups: string[] }
export type WorkspaceDocument = DocumentAccess & {
  id: string; external_key: string; title: string; version: number; sensitivity_label: string
}
export type RefundPolicy = { version: number; automatic_limit_paise: number; currency: 'INR' }
export type RefundPolicyVersion = RefundPolicy & { change_note: string; published_at: string | null }

export type Source = {
  chunk_id: string; tenant_id: string; title: string; external_key: string;
  version: number; position: number; content: string
}
export type KnowledgeAnswer = {
  status: 'answered' | 'insufficient_authorized_evidence'; answer: string;
  mode: 'extractive' | 'openai' | 'gateway'; sources: Record<string, Source>;
  claims: { text: string; source_id: string; quote: string }[]
}
export type DocumentInput = {
  external_key: string; title: string; version: number; sensitivity_label: 'internal' | 'restricted';
  tenant_wide: boolean; allowed_roles: string[]; allowed_groups: string[]; content: string
}
export type DocumentReceipt = { id: string; external_key: string; version: number; chunks: number; unchanged: boolean }
export type IngestionJob = {
  id: string; external_key: string; version: number; status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
  attempts: number; error: string | null; result: DocumentReceipt | null; created_at: string; updated_at: string
}
export type ToolField = { title?: string; type?: string; enum?: string[]; default?: string | number; minimum?: number; maximum?: number }
export type ToolDefinition = { name: string; writes: boolean; schema: { properties: Record<string, ToolField>; required?: string[] } }
export type AuditRecord = {
  id: string; request_id: string; tool_name: string; outcome: string; latency_ms: number; created_at: string
  approval_state: ApprovalStatus | null; approval_task_id: string | null; policy_version?: number | null
}
export type RefundReason = 'damaged' | 'late' | 'duplicate' | 'other'
export type ApprovalStatus = 'pending' | 'approved' | 'rejected'
export type RefundProposal = { order_reference: string; amount_paise: number; reason: RefundReason }
export type ApprovalTask = {
  id: string; requester_id: string; requester_name: string | null; status: ApprovalStatus; proposed_args: RefundProposal
  edited_args: RefundProposal | null; created_at: string; resolved_at: string | null
  result: { draft_id?: string } | null; policy_version?: number
}
export type Review = { action: 'approve' | 'reject' } |
  { action: 'edit'; amount_paise: number; reason: RefundReason }
export type ModelUsage = {
  month: string; budget_microusd: number; spent_microusd: number; held_microusd: number
}
export type ModelConfig = {
  mode: string; hosted_enabled: boolean; routes: string[]
  timeout_seconds: number; cache_ttl_seconds: number; output_tokens: number
}
export type ShopifyStatus = {
  configured: boolean; domain?: string; api_version?: string; currency?: string; can_execute?: boolean
}
export type ShopifyOrder = { reference: string; total_paise: number; status: string }
export type ShopifyRefund = {
  id: string; order_reference: string; amount_paise: number; status: string; external_refund_id: string | null
  policy_version?: number
}
export type ModelMetrics = {
  window_hours: number; outcomes: Record<string, number>
  attempt_p95_ms: number | null; ttft_p95_ms: number | null
  models: { model: string; attempts: number }[]
}
export type TraceSpan = {
  name: string; span_id: string; parent_id: string | null; offset_ms: number; duration_ms: number
  attributes: Record<string, string | number | boolean>
}
export type WorkspaceTrace = {
  id: string; operation: string; outcome: 'completed' | 'error'; created_at: string
  duration_ms: number; spans: TraceSpan[]
}
export type EvaluationReport = {
  suite_version: string; judge_enabled: boolean; cases: number; passed: boolean
  created_at: string; duration_ms: number
  categories: Record<string, { cases: number; passed: number; accuracy: number }>
  results: { id: string; category: string; passed: boolean }[]
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) { super(message); this.status = status }
}

export async function queryStream(question: string, onStage: (stage: string) => void): Promise<KnowledgeAnswer> {
  let response: Response
  try {
    response = await fetch('/api/knowledge/query/stream', {
      method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question }),
    })
  } catch { throw new ApiError(0, 'Cannot reach the workspace service. Check your connection and try again.') }
  if (!response.ok) {
    throw new ApiError(response.status, response.status === 401 ? 'Your session has expired. Sign in again.' : 'The answer request could not be completed.')
  }
  if (!response.body) throw new Error('Answer stream unavailable.')
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let pending = ''
  let answer: KnowledgeAnswer | undefined
  function consume(line: string) {
    if (!line.trim()) return
    const event = JSON.parse(line)
    if (event.type === 'error') throw new Error(event.message)
    if (event.type === 'stage') onStage(event.stage)
    if (event.type === 'answer') answer = event.answer
  }
  try {
    while (true) {
      const { done, value } = await reader.read()
      pending += decoder.decode(value, { stream: !done })
      const lines = pending.split('\n')
      pending = lines.pop() ?? ''
      lines.forEach(consume)
      if (done) break
    }
    consume(pending)
    if (!answer) throw new Error('The answer stream ended before completion. Try again.')
    return answer
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, { ...options, credentials: 'same-origin',
      headers: { ...(options?.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }), ...options?.headers } })
  } catch { throw new ApiError(0, 'Cannot reach the workspace service. Check your connection and try again.') }
  if (!response.ok) {
    let detail = 'The request could not be completed.'
    try {
      const body = await response.json()
      if (typeof body.detail === 'string') detail = body.detail
    } catch { /* Non-JSON responses can come from the reverse proxy. */ }
    throw new ApiError(response.status, detail)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export const api = {
  me: () => request<Workspace>('/api/auth/me'),
  refundPolicy: () => request<RefundPolicy>('/api/workspace/refund-policy'),
  refundPolicyHistory: (before?: number) => request<{
    versions: RefundPolicyVersion[]; has_more: boolean; maximum_automatic_limit_paise: number
  }>(`/api/workspace/refund-policy/history${before === undefined ? '' : `?before=${before}`}`),
  publishRefundPolicy: (body: { expected_version: number; automatic_limit_paise: number; change_note: string }) =>
    request<RefundPolicyVersion>('/api/workspace/refund-policy', {
      method: 'POST', body: JSON.stringify(body),
    }),
  workspaceMembers: (offset = 0) => request<{ members: WorkspaceMember[]; roles: string[]; has_more: boolean }>(
    `/api/workspace/members?offset=${offset}`,
  ),
  updateWorkspaceMember: (id: string, access: WorkspaceMemberAccess) =>
    request<WorkspaceMember>(`/api/workspace/members/${id}`, {
      method: 'POST', body: JSON.stringify(access),
    }),
  workspaceInvitations: (offset = 0) => request<{ invitations: WorkspaceInvitation[]; has_more: boolean }>(
    `/api/workspace/invitations?offset=${offset}`,
  ),
  inviteWorkspaceMember: (body: { email: string; roles: string[]; groups: string[] }) =>
    request<WorkspaceInvitation & { token: string }>('/api/workspace/invitations', {
      method: 'POST', body: JSON.stringify(body),
    }),
  revokeWorkspaceInvitation: (id: string) => request<void>(`/api/workspace/invitations/${id}/revoke`, {
    method: 'POST',
  }),
  acceptWorkspaceInvitation: (body: { token: string; display_name: string; password: string }) =>
    request<{ tenant: string; email: string }>('/api/workspace/accept-invitation', {
      method: 'POST', body: JSON.stringify(body),
    }),
  workspaceDocuments: (offset = 0) => request<{ documents: WorkspaceDocument[]; has_more: boolean }>(
    `/api/workspace/documents?offset=${offset}`,
  ),
  updateDocumentAccess: (id: string, access: DocumentAccess) =>
    request<WorkspaceDocument>(`/api/workspace/documents/${id}/access`, {
      method: 'POST', body: JSON.stringify(access),
    }),
  removeDocument: (id: string) => request<void>(`/api/workspace/documents/${id}/remove`, { method: 'POST' }),
  ingestionJobs: () => request<{ jobs: IngestionJob[] }>('/api/knowledge/jobs'),
  submitIngestion: (document: DocumentInput) => request<IngestionJob>('/api/knowledge/jobs', {
    method: 'POST', body: JSON.stringify(document),
  }),
  submitIngestionFile: (metadata: Omit<DocumentInput, 'content'>, file: File) => {
    const body = new FormData()
    body.append('metadata', JSON.stringify(metadata))
    body.append('file', file)
    return request<IngestionJob>('/api/knowledge/jobs/upload', { method: 'POST', body })
  },
  retryIngestion: (id: string) => request<IngestionJob>(`/api/knowledge/jobs/${id}/retry`, { method: 'POST' }),
  register: (body: { company_name: string; tenant: string; display_name: string; email: string; password: string }) =>
    request<Workspace>('/api/auth/register', { method: 'POST', body: JSON.stringify(body) }),
  login: (tenant: string, email: string, password: string) => request<Workspace>('/api/auth/login', {
    method: 'POST', body: JSON.stringify({ tenant, email, password }),
  }),
  logout: () => request<void>('/api/auth/logout', { method: 'POST' }),
  ready: () => request<{ status: string }>('/health/ready'),
  tools: () => request<{ tools: ToolDefinition[] }>('/api/tools/catalog'),
  invoke: (name: string, args: Record<string, string | number>) => request<{ result: unknown }>('/api/tools/invoke', {
    method: 'POST', body: JSON.stringify({ name, arguments: args }),
  }),
  audit: () => request<{ records: AuditRecord[] }>('/api/tools/audit'),
  approvals: (status: ApprovalStatus, offset: number) =>
    request<{ tasks: ApprovalTask[]; can_review: boolean; has_more: boolean }>(
      `/api/approvals?status=${status}&offset=${offset}`,
    ),
  review: (id: string, decision: Review, idempotency_key: string) => {
    const { action, ...fields } = decision
    return request<{ result: { approval_state: ApprovalStatus } }>(`/api/approvals/${id}/${action}`, {
      method: 'POST', body: JSON.stringify({ ...fields, idempotency_key }),
    })
  },
  config: () => request<{ sso_enabled: boolean }>('/api/auth/config'),
  modelUsage: () => request<ModelUsage>('/api/models/usage'),
  shopifyStatus: () => request<ShopifyStatus>('/api/integrations/shopify/status'),
  shopifyCheck: () => request<{ development_store: boolean }>('/api/integrations/shopify/check', { method: 'POST' }),
  shopifyOrders: () => request<{ orders: ShopifyOrder[] }>('/api/integrations/shopify/orders'),
  shopifyImport: (order_id: string) => request<ShopifyOrder>('/api/integrations/shopify/orders/import', {
    method: 'POST', body: JSON.stringify({ order_id }),
  }),
  shopifyRefunds: () => request<{ refunds: ShopifyRefund[] }>('/api/integrations/shopify/refunds'),
  shopifyExecute: (id: string, refresh = false) => request<{ status: string; error_code?: string | null }>(
    '/api/integrations/shopify/refunds/' + encodeURIComponent(id) + (refresh ? '/refresh' : '/execute'),
    { method: 'POST' },
  ),
  modelConfig: () => request<ModelConfig>('/api/models/config'),
  modelMetrics: () => request<ModelMetrics>('/api/models/metrics'),
  traces: () => request<{ traces: WorkspaceTrace[] }>('/api/operations/traces'),
  evaluation: () => request<{ report: EvaluationReport | null }>('/api/operations/evaluations'),
  runEvaluation: () => request<{ report: EvaluationReport }>('/api/operations/evaluations', { method: 'POST' }),
  query: (question: string) => request<KnowledgeAnswer>('/api/knowledge/query', {
    method: 'POST', body: JSON.stringify({ question }),
  }),
  ingest: (document: DocumentInput) => request<DocumentReceipt>('/api/knowledge/documents', {
    method: 'POST', body: JSON.stringify(document),
  }),
  upload: (metadata: Omit<DocumentInput, 'content'>, file: File) => {
    const body = new FormData()
    body.append('metadata', JSON.stringify(metadata)); body.append('file', file)
    return request<DocumentReceipt>('/api/knowledge/documents/upload', { method: 'POST', body })
  },
}
