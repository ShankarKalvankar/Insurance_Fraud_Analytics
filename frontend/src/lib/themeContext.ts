import { createContext, useContext } from 'react'

export type Theme = 'light' | 'dark'
export interface ThemeCtx {
  theme: Theme
  toggle: () => void
}

export const ThemeContext = createContext<ThemeCtx>({ theme: 'light', toggle: () => {} })
export const useTheme = () => useContext(ThemeContext)

export const THEME_KEY = 'fraud.theme'

/** Stored choice, else the operating-system preference. */
export function initialTheme(): Theme {
  try {
    const s = localStorage.getItem(THEME_KEY)
    if (s === 'light' || s === 'dark') return s
  } catch { /* storage blocked */ }
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

/** Chart colours cannot use Tailwind classes, so they follow the theme here. */
export function chartColors(theme: Theme) {
  return theme === 'dark'
    ? { grid: '#334155', axis: '#94a3b8', blue: '#60a5fa', orange: '#fb923c', green: '#34d399', purple: '#c084fc', grey: '#94a3b8', tipBg: '#0f172a', tipBorder: '#334155', tipText: '#e2e8f0' }
    : { grid: '#e2e8f0', axis: '#64748b', blue: '#2563eb', orange: '#ea580c', green: '#059669', purple: '#7c3aed', grey: '#64748b', tipBg: '#ffffff', tipBorder: '#cbd5e1', tipText: '#0f172a' }
}
