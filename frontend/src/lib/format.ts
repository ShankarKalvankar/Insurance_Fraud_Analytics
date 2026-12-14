const inr = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })

/** 850200 -> "₹8,50,200" (Indian digit grouping). */
export function rupees(n: number | null | undefined): string {
  return n == null || Number.isNaN(n) ? '—' : `₹${inr.format(n)}`
}

/** Compact form for KPI tiles: 1782686300 -> "₹178.3 Cr". */
export function rupeesShort(n: number): string {
  if (n >= 1e7) return `₹${(n / 1e7).toFixed(1)} Cr`
  if (n >= 1e5) return `₹${(n / 1e5).toFixed(1)} L`
  return rupees(n)
}

export const num = (n: number | null | undefined, digits = 0) =>
  n == null ? '—' : n.toLocaleString('en-IN', { maximumFractionDigits: digits, minimumFractionDigits: digits })

export const pct = (x: number | null | undefined, digits = 1) => (x == null ? '—' : `${(x * 100).toFixed(digits)}%`)

export function shortDate(iso: string | null | undefined): string {
  return iso ? iso.slice(0, 10) : '—'
}

export function dateTime(iso: string | null | undefined): string {
  return iso ? iso.replace('T', ' ').slice(0, 16) : '—'
}

/** "treating_doctor" -> "Treating doctor" */
export function label(snake: string): string {
  const s = snake.replace(/_/g, ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}
