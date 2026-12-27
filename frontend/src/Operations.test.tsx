// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { api, type EvaluationReport, type WorkspaceTrace } from './api'
import { EvaluationPanel, TraceInspector } from './Operations'

vi.mock('./api', () => ({ api: { traces: vi.fn(), evaluation: vi.fn(), runEvaluation: vi.fn() } }))
afterEach(() => { cleanup(); vi.resetAllMocks() })

it('renders recorded spans and refreshes traces', async () => {
  const trace: WorkspaceTrace = {
    id: 'abcdef1234567890', operation: 'knowledge.query', outcome: 'completed',
    created_at: '2026-01-01T12:00:00Z', duration_ms: 100,
    spans: [{ name: 'knowledge.rerank', span_id: '1', parent_id: null,
      offset_ms: 10, duration_ms: 40, attributes: {} }],
  }
  vi.mocked(api.traces).mockResolvedValue({ traces: [trace] })
  render(<TraceInspector />)
  expect(await screen.findByText('knowledge · rerank')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Refresh traces' }))
  expect(api.traces).toHaveBeenCalledTimes(2)
})

it('runs evaluations and shows category results', async () => {
  const report: EvaluationReport = {
    suite_version: '1.0.0', judge_enabled: false, cases: 70, passed: true,
    created_at: '2026-01-01T12:00:00Z', duration_ms: 120,
    categories: { grounding: { cases: 30, passed: 30, accuracy: 1 } }, results: [],
  }
  vi.mocked(api.evaluation).mockResolvedValue({ report: null })
  vi.mocked(api.runEvaluation).mockResolvedValue({ report })
  render(<EvaluationPanel />)
  fireEvent.click(await screen.findByRole('button', { name: 'Run evaluations' }))
  expect(await screen.findByText('30 / 30')).toBeTruthy()
  expect(screen.getByText('Passed')).toBeTruthy()
})
