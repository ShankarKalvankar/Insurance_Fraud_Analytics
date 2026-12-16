import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { AuthProvider } from './lib/auth'

function mount(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider><App /></AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const json = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }))

describe('login flow', () => {
  it('keeps a saved login when the page is loaded again (also under StrictMode)', async () => {
    localStorage.setItem('fraud.token', 'SAVED')
    const fetchMock = vi.fn((_u: string, _i?: RequestInit) => json({ detail: 'x' }, 500))
    vi.stubGlobal('fetch', fetchMock)
    const { StrictMode } = await import('react')
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <StrictMode><QueryClientProvider client={qc}><MemoryRouter initialEntries={['/']}><AuthProvider><App /></AuthProvider></MemoryRouter></QueryClientProvider></StrictMode>,
    )
    expect(await screen.findByText('Overview', { selector: 'a' })).toBeInTheDocument()
    expect(localStorage.getItem('fraud.token')).toBe('SAVED')
    expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/auth/logout'))).toBe(false)
  })

  beforeEach(() => localStorage.clear())
  afterEach(() => vi.unstubAllGlobals())

  it('sends an anonymous visitor to the login page', async () => {
    vi.stubGlobal('fetch', vi.fn(() => json({ detail: 'Missing bearer token' }, 401)))
    mount('/claims?risk=High')
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
  })

  it('shows the server error for a wrong password and keeps the user on the page', async () => {
    vi.stubGlobal('fetch', vi.fn(() => json({ detail: 'Invalid credentials' }, 401)))
    mount('/login')
    await screen.findByLabelText('Username')
    await userEvent.type(screen.getByLabelText('Username'), 'analyst')
    await userEvent.type(screen.getByLabelText('Password'), 'nope')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid credentials')
    expect(localStorage.getItem('fraud.token')).toBeNull()
  })

  it('stores the token and calls the API with it after a good login', async () => {
    const fetchMock = vi.fn((url: string, _init?: RequestInit) => (url.endsWith('/auth/login') ? json({ access_token: 'T0K' }) : json({ detail: 'x' }, 500)))
    vi.stubGlobal('fetch', fetchMock)
    mount('/login')
    await screen.findByLabelText('Username')
    await userEvent.type(screen.getByLabelText('Username'), 'analyst')
    await userEvent.type(screen.getByLabelText('Password'), 'right')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    await waitFor(() => expect(localStorage.getItem('fraud.token')).toBe('T0K'))
    await waitFor(() => expect(screen.getByText('Overview', { selector: 'a' })).toBeInTheDocument())
    await waitFor(() => {
      const overviewCall = fetchMock.mock.calls.find(([u]) => String(u).endsWith('/overview'))
      const headers = overviewCall?.[1]?.headers as Headers | undefined
      expect(headers?.get('Authorization')).toBe('Bearer T0K')
    })
  })
})
