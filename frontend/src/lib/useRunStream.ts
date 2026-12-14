import { useCallback, useEffect, useRef, useState } from 'react'
import { streamRun } from './sse'
import type { RunStep } from './types'

export type Phase = 'idle' | 'streaming' | 'waiting' | 'done' | 'error'

const MAX_RETRIES = 3

/**
 * Live steps of one run. Mount it with key={runId}: a new run means a new hook instance. Streams until the run pauses for approval or ends. After the human decision, call `resume()`:
 * it reconnects with ?after=<last step id>, so only the new steps arrive.
 */
export function useRunStream(runId: string | null) {
  const [steps, setSteps] = useState<RunStep[]>([])
  const [phase, setPhase] = useState<Phase>('idle')
  const [error, setError] = useState<string | null>(null)
  const [round, setRound] = useState(0) // bumped by resume() to open a new connection
  const last = useRef(0)

  useEffect(() => {
    if (!runId) return
    const ctl = new AbortController()
    let retries = 0
    const onStep = (s: RunStep) => {
      if (s.id <= last.current) return
      last.current = s.id
      setSteps((prev) => [...prev, s])
    }
    ;(async () => {
      setPhase('streaming')
      setError(null)
      while (!ctl.signal.aborted) {
        try {
          const end = await streamRun(runId, last.current, onStep, ctl.signal)
          if (!ctl.signal.aborted) setPhase(end === 'waiting_for_approval' ? 'waiting' : 'done')
          return
        } catch (e) {
          if (ctl.signal.aborted) return
          const status = (e as { status?: number }).status
          if (status === 401 || status === 404 || retries >= MAX_RETRIES) {
            setError(e instanceof Error ? e.message : 'Stream failed')
            setPhase('error')
            return
          }
          retries += 1
          await new Promise((r) => setTimeout(r, 500 * retries)) // reconnect from the last step seen
        }
      }
    })()
    return () => ctl.abort()
  }, [runId, round])

  const resume = useCallback(() => setRound((r) => r + 1), [])
  return { steps, phase, error, resume }
}
