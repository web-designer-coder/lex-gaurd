// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from './api'
import { ModelUsagePanel } from './ModelUsage'

vi.mock('./api', () => ({ api: { modelUsage: vi.fn(), modelMetrics: vi.fn(), modelConfig: vi.fn() } }))
afterEach(() => { cleanup(); vi.resetAllMocks() })

it('shows recorded spending and gateway latency when expanded', async () => {
  vi.mocked(api.modelConfig).mockResolvedValue({
    mode: 'gateway', hosted_enabled: true, routes: ['openai/example'],
    timeout_seconds: 20, cache_ttl_seconds: 300, output_tokens: 256,
  })
  vi.mocked(api.modelUsage).mockResolvedValue({
    month: '2026-01-01', budget_microusd: 5000000, spent_microusd: 120000, held_microusd: 0,
  })
  vi.mocked(api.modelMetrics).mockResolvedValue({
    window_hours: 24, outcomes: { completed: 2, cache_hit: 1 }, attempt_p95_ms: 290,
    ttft_p95_ms: 39, models: [{ model: 'openai/example', attempts: 2 }],
  })
  const { container } = render(<ModelUsagePanel />)
  const details = container.querySelector('details')!
  details.open = true
  fireEvent(details, new Event('toggle'))
  expect(await screen.findByText('290 ms')).toBeTruthy()
  expect(screen.getByText('39 ms')).toBeTruthy()
  expect(screen.getAllByText('openai/example')).toHaveLength(2)
  expect(screen.getByText('$0.12')).toBeTruthy()
})
