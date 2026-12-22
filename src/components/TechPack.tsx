import { useState } from 'react'

type Props = {
  apiBaseUrl: string
  fitId: string | null
  garmentName: string
  disabled: boolean
  customTexture: string | null
  bodyMeasurementsAvailable: boolean
}

async function textureDataUrl(url: string) {
  const blob = await (await fetch(url)).blob()
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.onerror = () => reject(new Error('Could not read fabric reference'))
    reader.readAsDataURL(blob)
  })
}

export default function TechPack({ apiBaseUrl, fitId, garmentName, disabled, customTexture, bodyMeasurementsAvailable }: Props) {
  const [exporting, setExporting] = useState<'pdf' | 'zip' | null>(null)
  const [message, setMessage] = useState<{ fitId: string; error: boolean; text: string } | null>(null)
  const exportPack = async (format: 'pdf' | 'zip') => {
    if (!fitId || disabled || exporting) return
    setExporting(format)
    setMessage(null)
    try {
      const reference = customTexture ? await textureDataUrl(customTexture) : null
      const response = await fetch(apiBaseUrl + '/api/tech-pack/export', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ fit_id: fitId, format, fabric_reference: reference }),
      })
      if (!response.ok) {
        const data = await response.json()
        throw new Error(typeof data.detail === 'string' ? data.detail : 'Tech Pack export failed')
      }
      const blob = await response.blob()
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `VST-${garmentName.toUpperCase()}-${fitId.slice(0, 8).toUpperCase()}-tech-pack.${format}`
      document.body.appendChild(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      setMessage({ fitId, error: false, text: 'Tech Pack downloaded.' })
    } catch (error) {
      setMessage({ fitId, error: true, text: error instanceof Error ? error.message : 'Tech Pack export failed' })
    } finally {
      setExporting(null)
    }
  }

  return (
    <section className="bg-white/5 border border-white/10 p-5 rounded-2xl space-y-3" aria-label="Tech Pack">
      <h3 className="text-[11px] font-bold text-[#D8B4FE] uppercase tracking-widest">Tech Pack</h3>
      <p className="text-xs leading-relaxed text-gray-300">Download a sample development specification with front and back views, measurements, design, and fitting results.</p>
      {!fitId && <p className="text-xs text-gray-400">Generate a body and complete garment fitting to enable export.</p>}
      {fitId && !bodyMeasurementsAvailable && <p className="text-xs text-amber-300">Regenerate the avatar to include all body measurements.</p>}
      {customTexture && <p className="text-xs text-gray-400">The uploaded fabric is included as a reference image.</p>}
      <div className="flex flex-col gap-2">
        <button type="button" onClick={() => exportPack('pdf')} disabled={!fitId || disabled || !!exporting} className="rounded-xl bg-[#D8B4FE] text-[#1a1a1a] p-3 text-xs font-bold disabled:opacity-50">{exporting === 'pdf' ? 'Preparing PDF…' : 'Download Tech Pack PDF'}</button>
        <button type="button" onClick={() => exportPack('zip')} disabled={!fitId || disabled || !!exporting} className="rounded-xl border border-white/15 px-3 py-3 text-xs text-gray-300 disabled:opacity-50">{exporting === 'zip' ? 'Preparing ZIP…' : 'Download complete ZIP'}</button>
      </div>
      <p className="text-[10px] text-gray-400">ZIP includes PDF, CSV, JSON, reference views and fitted GLB.</p>
      {message && message.fitId === fitId && <p role={message.error ? 'alert' : 'status'} className={`text-xs ${message.error ? 'text-red-400' : 'text-purple-300'}`}>{message.text}</p>}
    </section>
  )
}
