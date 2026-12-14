import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import { ToastProvider } from './components/Toast'

export interface Call { method: string; url: string; init?: RequestInit; body?: unknown }
type Handler = (call: Call) => Response | unknown | Promise<Response | unknown>

export const jsonRes = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

/** An SSE response that delivers `chunks` one by one (so events can be split across chunks), then stays open or closes. */
export function sseRes(chunks: string[], close = true) {
  const enc = new TextEncoder()
  const body = new ReadableStream({
    async start(c) {
      for (const ch of chunks) {
        c.enqueue(enc.encode(ch))
        await new Promise((r) => setTimeout(r, 1))
      }
      if (close) c.close()
    },
  })
  return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

export const sse = (event: string, data: unknown, id?: number) =>
  `${id ? `id: ${id}\n` : ''}event: ${event}\ndata: ${JSON.stringify(data)}\n\n`

/** Route-based fetch mock. Later routes win; every call is recorded in `calls`. */
export function mockFetch(routes: [string, RegExp, Handler][]) {
  const calls: Call[] = []
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    const call: Call = { method, url, init, body: init?.body ? JSON.parse(String(init.body)) : undefined }
    calls.push(call)
    for (const [m, re, h] of [...routes].reverse()) {
      if (m === method && re.test(url)) {
        const out = await h(call)
        return out instanceof Response ? out : jsonRes(out)
      }
    }
    throw new Error(`unmocked ${method} ${url}`)
  })
  vi.stubGlobal('fetch', fn)
  return calls
}

export function renderApp(ui: ReactElement, path = '/') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}
