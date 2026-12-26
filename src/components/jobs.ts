export type ActiveJobStatus = 'queued' | 'running'

type Job<T> = {
  job_id: string
  status: ActiveJobStatus | 'succeeded' | 'failed'
  result: T | null
  error: unknown
}

function errorMessage(detail: unknown, fallback: string): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map(item => item?.msg || fallback).join('; ')
  if (detail && typeof detail === 'object' && 'message' in detail && typeof detail.message === 'string') return detail.message
  return fallback
}

function pause(signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const abort = () => {
      clearTimeout(timer)
      reject(new DOMException('Job polling stopped', 'AbortError'))
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', abort)
      resolve()
    }, 750)
    if (signal?.aborted) abort()
    else signal?.addEventListener('abort', abort, { once: true })
  })
}

export async function runJob<T>(apiBaseUrl: string, kind: 'body' | 'fit', payload: unknown,
  onStatus: (status: ActiveJobStatus) => void, signal?: AbortSignal): Promise<T> {
  onStatus('queued')
  const response = await fetch(`${apiBaseUrl}/api/jobs/${kind}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload), signal,
  })
  if (response.status === 507) throw new Error('Storage full. Ask the owner to archive old fittings.')
  const submitted = await response.json()
  if (!response.ok) throw new Error(errorMessage(submitted.detail, 'Could not submit Blender job'))
  while (true) {
    const polling = await fetch(`${apiBaseUrl}/api/jobs/${submitted.job_id}`, { signal, cache: 'no-store' })
    const job = await polling.json() as Job<T> & { detail?: unknown }
    if (!polling.ok) throw new Error(errorMessage(job.detail, 'Could not check Blender job'))
    if (job.status === 'succeeded' && job.result) return job.result
    if (job.status === 'failed') throw new Error(errorMessage(job.error, 'Blender job failed'))
    if (job.status !== 'queued' && job.status !== 'running') throw new Error('Unexpected job status')
    onStatus(job.status)
    await pause(signal)
  }
}
