import { ApiError, authHeaders, getToken, handleUnauthorized } from './api'
import type { RunStep } from './types'

export type StreamEnd = 'waiting_for_approval' | 'done' | 'timeout'

/** Parse "event:/data:/id:" blocks out of a text stream. Handles blocks split across network chunks. */
export class SseParser {
  private buf = ''
  push(chunk: string): { event: string; data: string; id?: string }[] {
    this.buf += chunk.replace(/\r\n/g, '\n')
    const out: { event: string; data: string; id?: string }[] = []
    let i: number
    while ((i = this.buf.indexOf('\n\n')) >= 0) {
      const block = this.buf.slice(0, i)
      this.buf = this.buf.slice(i + 2)
      let event = 'message'
      let id: string | undefined
      const data: string[] = []
      for (const line of block.split('\n')) {
        if (line.startsWith(':') || line.startsWith('retry:')) continue
        if (line.startsWith('event:')) event = line.slice(6).trim()
        else if (line.startsWith('id:')) id = line.slice(3).trim()
        else if (line.startsWith('data:')) data.push(line.slice(5).trim())
      }
      if (data.length || event !== 'message') out.push({ event, data: data.join('\n'), id })
    }
    return out
  }
}

/**
 * Read a run's step events with fetch (so the Authorization header can be sent; EventSource cannot).
 * Resolves with how the stream ended. `after` = last step id already seen, so a reconnect only gets new steps.
 */
export async function streamRun(
  runId: string,
  after: number,
  onStep: (s: RunStep) => void,
  signal: AbortSignal,
): Promise<StreamEnd> {
  const sent = getToken()
  const res = await fetch(`/api/runs/${encodeURIComponent(runId)}/stream?after=${after}`, {
    headers: { ...authHeaders(), Accept: 'text/event-stream' },
    signal,
  })
  if (res.status === 401) handleUnauthorized(sent)
  if (!res.ok || !res.body) throw new ApiError(res.status, `Could not open the run stream (${res.status})`)
  const reader = res.body.getReader()
  const dec = new TextDecoder()
  const parser = new SseParser()
  for (;;) {
    const { done, value } = await reader.read()
    if (done) throw new ApiError(0, 'The stream closed unexpectedly')
    for (const ev of parser.push(dec.decode(value, { stream: true }))) {
      if (ev.event === 'step') onStep(JSON.parse(ev.data) as RunStep)
      else if (ev.event === 'waiting_for_approval' || ev.event === 'done' || ev.event === 'timeout') {
        await reader.cancel()
        return ev.event
      }
    }
  }
}
