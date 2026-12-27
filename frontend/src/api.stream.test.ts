import { afterEach, expect, it, vi } from 'vitest'
import { queryStream } from './api'

afterEach(() => vi.unstubAllGlobals())

function wire(text: string) {
  const bytes = new TextEncoder().encode(text)
  return new Response(new ReadableStream({
    start(controller) {
      // Split every byte, including the multibyte currency symbol.
      for (const byte of bytes) controller.enqueue(new Uint8Array([byte]))
      controller.close()
    },
  }))
}

it('parses chunk boundaries and only returns a completed answer', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(wire(
    JSON.stringify({ type: 'stage', stage: 'retrieving' }) + '\n' +
    JSON.stringify({ type: 'answer', answer: { status: 'answered', answer: '₹1,000', sources: {} } }) + '\n',
  )))
  const stage = vi.fn()
  const result = await queryStream('Question', stage)
  expect(result.answer).toBe('₹1,000')
  expect(stage).toHaveBeenCalledWith('retrieving')
})

it('rejects a disconnected or failed stream without showing a partial answer', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(wire('{"type":"stage","stage":"selecting"}\n')))
  await expect(queryStream('Question', vi.fn())).rejects.toThrow('before completion')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(wire('{"type":"error","message":"Unavailable"}\n')))
  await expect(queryStream('Question', vi.fn())).rejects.toThrow('Unavailable')
})

it('preserves expired session handling', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('', { status: 401 })))
  await expect(queryStream('Question', vi.fn())).rejects.toMatchObject({ status: 401 })
})
