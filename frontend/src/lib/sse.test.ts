import { beforeEach, describe, expect, it, vi } from 'vitest'
import { setToken, setUnauthorizedHandler } from './api'
import { SseParser, streamRun } from './sse'
import { mockFetch, sse, sseRes } from '../test-utils'

const step = (id: number, node: string) => ({ id, node, status: 'ok', started_at: null, finished_at: null, summary: node, tokens: null, cost: null })

describe('SseParser', () => {
  it('handles events split across chunks and ignores comments', () => {
    const p = new SseParser()
    const text = `retry: 3000\n\n: keep-alive\n\n${sse('step', step(1, 'score'), 1)}${sse('done', { status: 'completed' })}`
    const out = [...p.push(text.slice(0, 30)), ...p.push(text.slice(30, 90)), ...p.push(text.slice(90))]
    expect(out.map((e) => e.event)).toEqual(['step', 'done'])
    expect(JSON.parse(out[0].data).node).toBe('score')
    expect(out[0].id).toBe('1')
  })
})

describe('streamRun', () => {
  beforeEach(() => { setToken('T0K'); vi.unstubAllGlobals() })

  it('sends the bearer token and ?after, delivers steps in order, and stops at the approval pause', async () => {
    const calls = mockFetch([['GET', /\/stream/, () => sseRes([sse('step', step(4, 'investigate'), 4).slice(0, 25), sse('step', step(4, 'investigate'), 4).slice(25) + sse('step', step(5, 'approve'), 5), sse('waiting_for_approval', { status: 'waiting_for_approval' })], false)]])
    const seen: number[] = []
    const end = await streamRun('RUN-1', 3, (s) => seen.push(s.id), new AbortController().signal)
    expect(end).toBe('waiting_for_approval')
    expect(seen).toEqual([4, 5])
    expect(calls[0].url).toBe('/api/runs/RUN-1/stream?after=3')
    expect(new Headers(calls[0].init?.headers).get('Authorization')).toBe('Bearer T0K')
  })

  it('a 401 sends the user back to login', async () => {
    const onUnauth = vi.fn()
    setUnauthorizedHandler(onUnauth)
    mockFetch([['GET', /\/stream/, () => new Response('no', { status: 401 })]])
    await expect(streamRun('R', 0, () => {}, new AbortController().signal)).rejects.toMatchObject({ status: 401 })
    expect(onUnauth).toHaveBeenCalled()
  })

  it('treats a stream that closes without an end event as an error (so the caller can reconnect)', async () => {
    mockFetch([['GET', /\/stream/, () => sseRes([sse('step', step(1, 'score'), 1)])]])
    await expect(streamRun('R', 0, () => {}, new AbortController().signal)).rejects.toThrow(/closed unexpectedly/)
  })
})
