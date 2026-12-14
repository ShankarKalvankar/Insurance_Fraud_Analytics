import { describe, expect, it } from 'vitest'
import { apiQuery, parseFilters, toSearchParams } from './claimFilters'
import { label, pct, rupees, rupeesShort } from './format'

describe('format', () => {
  it('groups rupees the Indian way', () => {
    expect(rupees(850200)).toBe('₹8,50,200')
    expect(rupees(null)).toBe('—')
  })
  it('shortens big amounts', () => {
    expect(rupeesShort(1782686300)).toBe('₹178.3 Cr')
  })
  it('formats percentages and labels', () => {
    expect(pct(0.0581)).toBe('5.8%')
    expect(label('treating_doctor')).toBe('Treating doctor')
  })
})

describe('claim filters in the URL', () => {
  it('round-trips through the query string', () => {
    const p = new URLSearchParams('risk=High,Medium&hospital=H05&alert=1&sort=claim_amount&order=asc&q=Patel')
    const f = parseFilters(p)
    expect(f.risk).toEqual(['High', 'Medium'])
    expect(f.alert).toBe(true)
    expect(parseFilters(toSearchParams(f))).toEqual(f)
  })
  it('keeps the URL clean when nothing is set', () => {
    expect(toSearchParams(parseFilters(new URLSearchParams())).toString()).toBe('')
  })
  it('maps to the API parameter names', () => {
    const q = apiQuery(parseFilters(new URLSearchParams('risk=High&hospital=H05&from=2026-01-01')), 2, 200)
    const u = new URLSearchParams(q)
    expect(u.get('risk_band')).toBe('High')
    expect(u.get('hospital_id')).toBe('H05')
    expect(u.get('date_from')).toBe('2026-01-01')
    expect(u.get('page')).toBe('2')
    expect(u.has('status')).toBe(false)
  })
  it('ignores a bad sort order', () => {
    expect(parseFilters(new URLSearchParams('order=sideways')).order).toBe('desc')
  })
})
