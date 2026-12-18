import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthProvider } from '../lib/auth'
import { setToken } from '../lib/api'
import { ThemeProvider } from '../lib/theme'
import { mockFetch, renderApp } from '../test-utils'
import Layout from './Layout'
import { CountUp, GlassStatSkeletons, GlassTiles, PageHeader, Sparkline, Stat, TableView } from './ui'

/** The test setup reports "reduce motion"; these tests switch motion back on to check the count-up itself. */
function allowMotion() {
  const real = window.matchMedia
  window.matchMedia = ((q: string) => ({ matches: false, media: q, onchange: null, addListener: () => {}, removeListener: () => {}, addEventListener: () => {}, removeEventListener: () => {}, dispatchEvent: () => false })) as typeof window.matchMedia
  return () => { window.matchMedia = real }
}

describe('CountUp', () => {
  afterEach(() => vi.useRealTimers())

  it('shows the exact value at once when motion is reduced', () => {
    const { container } = render(<CountUp value="93.5" />)
    expect(container.textContent).toBe('93.5')
  })

  it('counts up once, ends on the exact text, and jumps straight to a new value', () => {
    const restore = allowMotion()
    vi.useFakeTimers({ toFake: ['requestAnimationFrame', 'cancelAnimationFrame', 'performance'] })
    try {
      const { container, rerender } = render(<CountUp value="1,284" />)
      act(() => { vi.advanceTimersByTime(120) })
      expect(container.textContent).not.toBe('1,284') // still counting
      expect(container.textContent).toMatch(/^[\d,]+$/) // same format while counting
      act(() => { vi.advanceTimersByTime(2000) })
      expect(container.textContent).toBe('1,284')

      const second = render(<CountUp value="₹4.2 Cr" />)
      act(() => { vi.advanceTimersByTime(100) })
      second.rerender(<CountUp value="₹5.0 Cr" />) // e.g. a slider moved mid-count
      expect(second.container.textContent).toBe('₹5.0 Cr')
      act(() => { vi.advanceTimersByTime(2000) })
      expect(second.container.textContent).toBe('₹5.0 Cr')
      rerender(<CountUp value="1,300" />)
      expect(container.textContent).toBe('1,300')
    } finally {
      restore()
    }
  })

  it('leaves text without a number alone', () => {
    const restore = allowMotion()
    try {
      const { container } = render(<CountUp value="v-xgbx" />)
      expect(container.textContent).toBe('v-xgbx')
    } finally {
      restore()
    }
  })
})

describe('Stat, Sparkline, TableView', () => {
  it('a stat tile with a link is one link that says what it is', () => {
    renderApp(<Stat label="High risk" value="580" hint="6.2% of scored claims" to="/claims?risk=High" trend={[1, 2, 3]} />)
    const link = screen.getByRole('link', { name: /High risk/ })
    expect(link).toHaveAttribute('href', '/claims?risk=High')
    expect(within(link).getByText('580')).toBeInTheDocument()
  })
  it('draws a trend only with two or more points, and hides it from screen readers', () => {
    const { container, rerender } = render(<Sparkline data={[3, 5, 4, 8]} />)
    const svg = container.querySelector('svg')!
    expect(svg).toHaveAttribute('aria-hidden', 'true')
    expect(svg.querySelector('path')?.getAttribute('d')).toMatch(/^M[\d.]+,[\d.]+( L[\d.]+,[\d.]+){3}$/)
    rerender(<Sparkline data={[3]} />)
    expect(container.querySelector('svg')).toBeNull()
  })
  it('the table view lists the same numbers as the chart', async () => {
    render(<TableView caption="Claims per month" head={['Month', 'Claims']} rows={[['2026-01', '1,200'], ['2026-02', '1,350']]} />)
    await userEvent.click(screen.getByText('Table view'))
    const table = screen.getByRole('table', { name: 'Claims per month' })
    expect(within(table).getAllByRole('row')).toHaveLength(3)
    expect(within(table).getByText('1,350')).toBeInTheDocument()
  })
})

describe('app shell', () => {
  beforeEach(() => { vi.unstubAllGlobals(); localStorage.clear(); document.documentElement.classList.remove('dark'); setToken('T0K') })

  const shell = (path: string) => renderApp(<ThemeProvider><AuthProvider><Layout /></AuthProvider></ThemeProvider>, path)

  it('shows where you are, who is signed in and which LLM runs', async () => {
    mockFetch([
      ['GET', /\/api\/health/, () => ({ llm_provider: 'mock' })],
      ['GET', /\/api\/me$/, () => ({ username: 'analyst' })],
    ])
    shell('/model')
    const crumb = screen.getByRole('navigation', { name: 'Breadcrumb' })
    expect(crumb).toHaveTextContent('Governance/Model monitor')
    expect(await screen.findByText('analyst')).toBeInTheDocument()
    expect(await screen.findByText('Mock LLM')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Model monitor' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('button', { name: 'Sign out' })).toBeInTheDocument()
  })

  it('names a real provider instead of the mock warning', async () => {
    mockFetch([['GET', /\/api\/health/, () => ({ llm_provider: 'ollama' })], ['GET', /\/api\/me$/, () => ({ username: 'analyst' })]])
    shell('/')
    expect(await screen.findByText('LLM: ollama')).toBeInTheDocument()
    expect(screen.queryByText('Mock LLM')).not.toBeInTheDocument()
  })

  it('opens the menu on small screens and closes it with Esc or a link', async () => {
    mockFetch([['GET', /\/api\/health/, () => ({ llm_provider: 'mock' })], ['GET', /\/api\/me$/, () => ({ username: 'analyst' })]])
    shell('/')
    const aside = screen.getByRole('navigation', { name: 'Main' }).closest('aside')!
    expect(aside.className).toContain('-translate-x-full')
    await userEvent.click(screen.getByRole('button', { name: 'Open menu' }))
    expect(aside.className).not.toContain('-translate-x-full')
    await userEvent.keyboard('{Escape}')
    expect(aside.className).toContain('-translate-x-full')
    await userEvent.click(screen.getByRole('button', { name: 'Open menu' }))
    await userEvent.click(screen.getByRole('link', { name: 'Alerts' }))
    expect(aside.className).toContain('-translate-x-full')
  })

  it('puts the page title on the dark band and keeps the page itself in main', () => {
    mockFetch([['GET', /\/api\/health/, () => ({ llm_provider: 'mock' })], ['GET', /\/api\/me$/, () => ({ username: 'analyst' })]])
    const page = (
      <div className="space-y-6">
        <PageHeader title="Overview" description="Portfolio risk at a glance" actions={<button>Export</button>} />
        <p>Body text</p>
      </div>
    )
    renderApp(<ThemeProvider><AuthProvider><Routes><Route element={<Layout />}><Route path="/" element={page} /></Route></Routes></AuthProvider></ThemeProvider>, '/')
    const band = screen.getByTestId('page-hero')
    expect(within(band).getByRole('heading', { level: 1, name: 'Overview' })).toBeInTheDocument()
    expect(within(band).getByText('Portfolio risk at a glance')).toBeInTheDocument()
    expect(within(band).getByRole('button', { name: 'Export' })).toBeInTheDocument()
    const main = screen.getByRole('main')
    expect(within(main).getByText('Body text')).toBeInTheDocument()
    expect(within(main).queryByRole('heading', { name: 'Overview' })).toBeNull()
  })

  it('puts glass stat tiles on the band under the title, and a tile with a link stays one link', () => {
    mockFetch([['GET', /\/api\/health/, () => ({ llm_provider: 'mock' })], ['GET', /\/api\/me$/, () => ({ username: 'analyst' })]])
    const page = (
      <div className="space-y-6">
        <PageHeader title="Overview" overlap={false}>
          <GlassTiles>
            <Stat glass label="Claims" value="11,547" trend={[3, 5, 4, 8]} />
            <Stat glass label="High risk" value="580" hint="6.2% of scored claims" to="/claims?risk=High" />
          </GlassTiles>
        </PageHeader>
        <p>Charts</p>
      </div>
    )
    renderApp(<ThemeProvider><AuthProvider><Routes><Route element={<Layout />}><Route path="/" element={page} /></Route></Routes></AuthProvider></ThemeProvider>, '/')
    const band = screen.getByTestId('page-hero')
    expect(within(band).getByText('11,547')).toBeInTheDocument()
    expect(within(band).getByRole('link', { name: /High risk/ })).toHaveAttribute('href', '/claims?risk=High')
    expect(within(screen.getByRole('main')).queryByText('11,547')).toBeNull()
    expect(within(screen.getByRole('main')).getByText('Charts')).toBeInTheDocument()
  })

  it('shows glass placeholders on the band while the numbers load', () => {
    const { container } = render(<GlassStatSkeletons count={3} />)
    const grid = container.firstElementChild!
    expect(grid).toHaveAttribute('aria-hidden', 'true') // the page's Spinner says "Loading…" for screen readers
    expect(grid.children).toHaveLength(3)
  })

  it('the top bar is see-through over the band and turns solid once the page scrolls', () => {
    mockFetch([['GET', /\/api\/health/, () => ({ llm_provider: 'mock' })], ['GET', /\/api\/me$/, () => ({ username: 'analyst' })]])
    shell('/')
    const bar = screen.getByRole('banner')
    expect(bar).not.toHaveAttribute('data-scrolled')
    try {
      Object.defineProperty(window, 'scrollY', { value: 120, configurable: true })
      fireEvent.scroll(window)
      expect(bar).toHaveAttribute('data-scrolled', 'true')
    } finally {
      Object.defineProperty(window, 'scrollY', { value: 0, configurable: true })
      fireEvent.scroll(window)
    }
    expect(bar).not.toHaveAttribute('data-scrolled')
  })

  it('a page header outside the shell still shows in place', () => {
    render(<PageHeader title="On its own" description="No shell around it" />)
    expect(screen.getByRole('heading', { level: 1, name: 'On its own' })).toBeInTheDocument()
    expect(screen.getByText('No shell around it')).toBeInTheDocument()
  })
})
