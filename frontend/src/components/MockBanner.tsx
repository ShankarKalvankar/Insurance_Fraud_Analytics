import { useQuery } from '@tanstack/react-query'

/** Shown whenever the backend runs the mock LLM, so nobody mistakes its output for a real model's. */
export default function MockBanner() {
  const h = useQuery({
    queryKey: ['health'],
    queryFn: async () => (await fetch('/api/health')).json() as Promise<{ llm_provider: string }>,
    staleTime: 60_000,
  })
  if (h.data?.llm_provider !== 'mock') return null
  return (
    <div role="status" className="border-b border-amber-300 bg-amber-100 px-4 py-1.5 text-center text-sm text-amber-900">
      <strong>Mock LLM is active.</strong> The agent's document reading, verdict and report are generated deterministically from stored data, not by a real model. Set <code>LLM_PROVIDER</code> in <code>.env</code> to use a real one.
    </div>
  )
}
