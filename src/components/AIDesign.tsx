import type { GarmentDesign, DesignResult } from './designTypes'

type Props = {
  design: GarmentDesign
  provider: 'local' | 'gemini' | null
  prompt: string
  onPromptChange: (prompt: string) => void
  onApply: () => void
  onReset: () => void
  disabled: boolean
  interpreting: boolean
  result: DesignResult | null
  error: string | null
}

export default function AIDesign({ design, provider, prompt, onPromptChange, onApply, onReset, disabled, interpreting, result, error }: Props) {
  return (
    <section className="bg-white/5 border border-white/10 p-5 rounded-2xl space-y-3" aria-label="AI Design">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-[11px] font-bold text-[#D8B4FE] uppercase tracking-widest">AI Design</h3>
        <span className="text-[10px] text-gray-400">{provider === 'gemini' ? 'Gemini' : provider === 'local' ? 'Local commands' : 'Service status unknown'}</span>
      </div>
      <form className="space-y-3" onSubmit={event => { event.preventDefault(); onApply() }}>
        <label htmlFor="design-prompt" className="text-xs text-gray-300">Describe changes to the selected garment</label>
        <textarea id="design-prompt" rows={3} maxLength={500} value={prompt} onChange={event => onPromptChange(event.target.value)} disabled={disabled} placeholder="Make it oversized, blue, and shorten sleeves by 3 cm" className="w-full rounded-xl bg-black/20 border border-white/15 p-3 text-sm text-white placeholder:text-gray-500 focus:outline-none focus:border-[#D8B4FE] resize-y" />
        <div className="flex gap-2">
          <button type="submit" disabled={disabled || !prompt.trim()} className="flex-1 rounded-xl bg-[#D8B4FE] text-[#1a1a1a] p-3 text-xs font-bold disabled:opacity-50">{interpreting ? 'Interpreting…' : 'Apply design'}</button>
          <button type="button" onClick={onReset} disabled={disabled} className="rounded-xl border border-white/15 px-3 text-xs text-gray-300 disabled:opacity-50">Reset</button>
        </div>
      </form>
      <dl className="grid grid-cols-2 gap-2 text-xs text-gray-400">
        <dt>Fit</dt><dd className="capitalize text-white">{design.fit}</dd>
        <dt>Hem change</dt><dd className="text-white">{design.length_delta_cm > 0 ? '+' : ''}{design.length_delta_cm} cm</dd>
        <dt>Sleeve change</dt><dd className="text-white">{design.sleeve_delta_cm > 0 ? '+' : ''}{design.sleeve_delta_cm} cm</dd>
        <dt>Color</dt><dd className="flex items-center gap-1 text-white">{design.color && <span className="w-3 h-3 rounded-full border border-white/20" style={{ background: design.color }} />}{design.color ?? 'Original'}</dd>
        <dt>Fabric</dt><dd className="capitalize text-white">{design.pattern}</dd>
      </dl>
      {result && <div role="status" className="space-y-1 text-xs"><p className="text-purple-300">{result.summary}</p>{result.unsupported.map(item => <p key={item} className="text-amber-300">{item}</p>)}</div>}
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </section>
  )
}
