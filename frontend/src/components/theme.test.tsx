import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthProvider } from '../lib/auth'
import { setToken } from '../lib/api'
import { ThemeProvider } from '../lib/theme'
import { initialTheme } from '../lib/themeContext'
import { mockFetch, renderApp } from '../test-utils'
import Layout from './Layout'
import { RiskBadge, Spinner } from './ui'

beforeEach(() => { vi.unstubAllGlobals(); localStorage.clear(); document.documentElement.classList.remove('dark'); setToken('T0K') })

describe('dark mode', () => {
  it('toggles the dark class on <html>, remembers the choice and offers the way back', async () => {
    mockFetch([['GET', /\/api\/health/, () => ({ llm_provider: 'mock' })]])
    renderApp(<ThemeProvider><AuthProvider><Layout /></AuthProvider></ThemeProvider>)
    const btn = screen.getByRole('button', { name: /Dark/ })
    expect(btn).toHaveAttribute('aria-pressed', 'false')
    await userEvent.click(btn)
    expect(document.documentElement).toHaveClass('dark')
    expect(localStorage.getItem('fraud.theme')).toBe('dark')
    expect(screen.getByRole('button', { name: /Light/ })).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByRole('button', { name: /Light/ }))
    expect(document.documentElement).not.toHaveClass('dark')
    expect(localStorage.getItem('fraud.theme')).toBe('light')
  })
  it('starts from the stored choice', () => {
    localStorage.setItem('fraud.theme', 'dark')
    expect(initialTheme()).toBe('dark')
  })
  it('has a Model monitor link in the navigation', () => {
    mockFetch([['GET', /\/api\/health/, () => ({ llm_provider: 'mock' })]])
    renderApp(<ThemeProvider><AuthProvider><Layout /></AuthProvider></ThemeProvider>)
    expect(screen.getByRole('link', { name: 'Model monitor' })).toHaveAttribute('href', '/model')
  })
})

describe('bands without colour', () => {
  it('each band has its own shape as well as its name', () => {
    const { container } = renderApp(<><RiskBadge band="High" /><RiskBadge band="Medium" /><RiskBadge band="Low" /></>)
    const text = container.textContent
    expect(text).toContain('▲High')
    expect(text).toContain('◆Medium')
    expect(text).toContain('●Low')
  })
})

describe('loading', () => {
  it('skeleton still announces itself', () => {
    renderApp(<Spinner text="Loading claims…" />)
    expect(screen.getByRole('status')).toHaveTextContent('Loading claims…')
  })
})
