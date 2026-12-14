import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import DocumentViewer from './DocumentViewer'
import { RuleFactors, ShapBars } from './Explain'
import { RiskBadge } from './ui'
import type { DocsResponse } from '../lib/types'

const docs: DocsResponse = {
  claim_id: 'C1',
  documents: [
    {
      document_id: 'D1', file_name: 'bill.jpg', mime_type: 'image/jpeg', uploaded_at: '2026-01-01 10:00:00', uploaded_by: 'Hospital',
      doc_type: 'Itemized bill', url: '/api/documents/D1/file', file_exists: false, duplicate_of: null,
      fields: [
        { field_name: 'bill_total', value: '571500', confidence: 0.977, expected: 850200, status: 'mismatch', severity: 'high', note: 'Bill total 571,500 vs claimed 850,200' },
        { field_name: 'policy_number', value: 'P-1', confidence: 0.69, expected: 'P-1', status: 'uncertain', severity: null, note: 'OCR confidence 0.69 is below 0.75' },
        { field_name: 'patient_name', value: 'A B', confidence: 0.98, expected: 'A B', status: 'match', severity: null, note: null },
      ],
    },
  ],
  mismatches: [{ document_id: 'D1', doc_type: 'Itemized bill', field_name: 'bill_total', value: '571500', expected: 850200, severity: 'high', note: 'Bill total 571,500 vs claimed 850,200' }],
  summary: { documents: 1, fields: 3, mismatches: 1, uncertain: 1, duplicates: 0 },
}

describe('DocumentViewer', () => {
  it('highlights mismatches and low-confidence fields, with text and not only colour', () => {
    const { container } = render(<DocumentViewer data={docs} />)
    expect(screen.getByRole('alert')).toHaveTextContent('Bill total 571,500 vs claimed 850,200')
    expect(container.querySelector('tr[data-status="mismatch"]')).toHaveClass('bg-red-50')
    expect(container.querySelector('tr[data-status="uncertain"]')).toHaveClass('bg-amber-50')
    expect(screen.getByText(/Mismatch/)).toBeInTheDocument()
    expect(screen.getByText(/Low confidence/)).toBeInTheDocument()
    expect(screen.getByText(/file for this document is missing/)).toBeInTheDocument()
  })
  it('says so when there are no documents', () => {
    render(<DocumentViewer data={{ ...docs, documents: [], mismatches: [] }} />)
    expect(screen.getByText(/No documents were uploaded/)).toBeInTheDocument()
  })
})

describe('explanations', () => {
  it('sums rule points', () => {
    render(<RuleFactors factors={[{ factor: 'AMOUNT_VS_NORM', detail: 'x', points: 35 }, { factor: 'WATCHLIST_HOSPITAL', detail: 'y', points: 25 }]} />)
    expect(screen.getByText('60')).toBeInTheDocument()
  })
  it('shows the SHAP text', () => {
    render(<ShapBars reasons={[{ feature: 'a', value: 1, contribution: 1.2, text: 'Amount is 2.66x the norm: +1.20' }]} />)
    expect(screen.getByText(/2.66x the norm/)).toBeInTheDocument()
  })
  it('writes the band out as text', () => {
    render(<RiskBadge band="High" />)
    expect(screen.getByText('High')).toBeInTheDocument()
    render(<RiskBadge band={null} />)
    expect(screen.getByText('Not scored')).toBeInTheDocument()
  })
})
