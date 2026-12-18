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

/**
 * Chart colours cannot use Tailwind classes, so they follow the theme here. Series 1-3 (blue, orange, teal) are the
 * validated `--color-viz-*` steps from index.css (dataviz validator: all checks pass on #ffffff / #0f172a). Grid and
 * axes are recessive hairlines; reference lines use the secondary ink.
 */
export function chartColors(theme: Theme) {
  return theme === 'dark'
    ? { grid: '#1e293b', axis: '#94a3b8', baseline: '#334155', blue: '#338ced', orange: '#e76624', teal: '#00a888', grey: '#94a3b8', surface: '#0f172a', tipBg: '#0f172a', tipBorder: '#334155', tipText: '#e2e8f0', track: '#1e293b' }
    : { grid: '#e9edf3', axis: '#64748b', baseline: '#cbd5e1', blue: '#257de0', orange: '#e0601c', teal: '#00a07f', grey: '#64748b', surface: '#ffffff', tipBg: '#ffffff', tipBorder: '#e2e8f0', tipText: '#0f172a', track: '#eef2f7' }
}

/** Tooltip box for Recharts, matching the cards. */
export const tipStyle = (C: ReturnType<typeof chartColors>) => ({
  background: C.tipBg, border: `1px solid ${C.tipBorder}`, borderRadius: 10, color: C.tipText, fontSize: 12,
  boxShadow: '0 10px 24px -8px rgb(15 23 42 / 0.25)', padding: '8px 10px',
})
