import { useEffect, useState } from 'react'

export function StorageMeter({ base, refresh }: { base: string, refresh?: string | null }) {
  const [usage, setUsage] = useState<{ used: number; limit: number; full: boolean }>()
  useEffect(() => {
    const controller = new AbortController()
    fetch(base + '/api/preview/storage', { signal: controller.signal })
      .then(response => response.ok ? response.json() : null)
      .then(data => { if (data?.limit && !controller.signal.aborted) setUsage(data) })
      .catch(() => {})
    return () => controller.abort()
  }, [base, refresh])
  if (!usage) return null
  return <span className={usage.full || usage.used >= usage.limit * 0.8 ? 'text-xs text-amber-300' : 'text-xs text-gray-400'}>
    {usage.full ? 'Storage full' : 'Spark'} · {Math.ceil(usage.used / 1e6)}/{usage.limit / 1e6} MB
  </span>
}
