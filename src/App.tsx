import React, { Suspense, useState, useEffect } from 'react'
import { Canvas } from '@react-three/fiber'
import { OrbitControls, useGLTF } from '@react-three/drei'
import { BrowserRouter as Router, Routes, Route } from 'react-router-dom'
import * as THREE from 'three'
import Landing from './Landing'
import AIDesign from './components/AIDesign'
import TechPack from './components/TechPack'
import { defaultDesign, type GarmentDesign, type DesignResult } from './components/designTypes'

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000').trim().replace(/\/+$/, '')

function FittedGarmentModel({ modelPath, customTexture, onReady }: {
  modelPath: string
  customTexture: string | null
  onReady: (path: string) => void
}) {
  const { scene } = useGLTF(modelPath)
  const garment = React.useMemo(() => {
    const clone = scene.clone(true)
    clone.traverse(object => {
      if (object instanceof THREE.Mesh) {
        object.material = Array.isArray(object.material)
          ? object.material.map(material => material.clone())
          : object.material.clone()
      }
    })
    return clone
  }, [scene])

  useEffect(() => {
    return () => {
      garment.traverse(object => {
        if (!(object instanceof THREE.Mesh)) return
        const materials = Array.isArray(object.material) ? object.material : [object.material]
        materials.forEach(material => material.dispose())
      })
    }
  }, [garment])

  useEffect(() => {
    if (!customTexture) return
    let cancelled = false
    const restored: Array<{ material: THREE.MeshStandardMaterial, map: THREE.Texture | null }> = []
    const texture = new THREE.TextureLoader().load(customTexture, loaded => {
      if (cancelled) return
      loaded.colorSpace = THREE.SRGBColorSpace
      loaded.flipY = false
      garment.traverse(object => {
        if (!(object instanceof THREE.Mesh)) return
        const materials = Array.isArray(object.material) ? object.material : [object.material]
        materials.forEach(material => {
          if (!(material instanceof THREE.MeshStandardMaterial)) return
          restored.push({ material, map: material.map })
          material.map = loaded
          material.needsUpdate = true
        })
      })
    })
    return () => {
      cancelled = true
      restored.forEach(({ material, map }) => {
        material.map = map
        material.needsUpdate = true
      })
      texture.dispose()
    }
  }, [garment, customTexture])

  useEffect(() => {
    onReady(modelPath)
  }, [modelPath, onReady])

  return <primitive object={garment} />
}

class GarmentLoadBoundary extends React.Component<{
  children: React.ReactNode
  onError: () => void
}, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidCatch() {
    this.props.onError()
  }

  render() {
    return this.state.failed ? null : this.props.children
  }
}

function GeneratedBodyModel({ modelPath, garmentPath, customTexture, onGarmentReady, onGarmentError }: {
  modelPath: string
  garmentPath: string | null
  customTexture: string | null
  onGarmentReady: (path: string) => void
  onGarmentError: (path: string) => void
}) {
  const { scene } = useGLTF(modelPath)
  const body = React.useMemo(() => scene.clone(true), [scene])
  const centerOffset = React.useMemo(() => {
    return new THREE.Box3().setFromObject(body).getCenter(new THREE.Vector3()).negate()
  }, [body])

  // Both assets were exported in the same coordinates. Apply one shared
  // translation, preserving garment scale and position relative to the body.
  return (
    <group position={centerOffset}>
      <primitive object={body} />
      {garmentPath && (
        <GarmentLoadBoundary key={garmentPath} onError={() => onGarmentError(garmentPath)}>
          <Suspense fallback={null}>
            <FittedGarmentModel modelPath={garmentPath} customTexture={customTexture} onReady={onGarmentReady} />
          </Suspense>
        </GarmentLoadBoundary>
      )}
    </group>
  )
}

function Loader() {
  return (
    <mesh>
      <boxGeometry args={[0.5, 0.5, 0.5]} />
      <meshStandardMaterial color="#666666" wireframe />
    </mesh>
  )
}

const measurementFields = [
  { key: 'height', label: 'Height', initial: '175', min: 100, max: 250 },
  { key: 'chest', label: 'Chest', initial: '100', min: 40, max: 200 },
  { key: 'waist', label: 'Waist', initial: '85', min: 40, max: 200 },
  { key: 'hips', label: 'Hips', initial: '98', min: 40, max: 200 },
  { key: 'shoulders', label: 'Shoulder width', initial: '46', min: 20, max: 100 },
  { key: 'neck', label: 'Neck', initial: '39', min: 20, max: 100 },
  { key: 'arm_length', label: 'Arm length', initial: '62', min: 20, max: 120 },
  { key: 'inseam', label: 'Inseam', initial: '84', min: 30, max: 150 },
] as const

type MeasurementKey = typeof measurementFields[number]['key']
type MeasurementInputs = Record<MeasurementKey, string>
type Measurements = Record<MeasurementKey, number>

const defaultMeasurements = Object.fromEntries(
  measurementFields.map(({ key, initial }) => [key, initial])
) as MeasurementInputs

function DressingRoom() {
  const [activeGarment, setActiveGarment] = useState('shirt')
  const [simulateCloth, setSimulateCloth] = useState(false)
  const [designs, setDesigns] = useState<Record<string, GarmentDesign>>({})
  const [designPrompt, setDesignPrompt] = useState('')
  const [designProvider, setDesignProvider] = useState<'local' | 'gemini' | null>(null)
  const [designResult, setDesignResult] = useState<DesignResult | null>(null)
  const [designError, setDesignError] = useState<string | null>(null)
  const [isInterpreting, setIsInterpreting] = useState(false)
  const activeDesign = designs[activeGarment] ?? defaultDesign
  const [bodyId, setBodyId] = useState<string | null>(null)
  const [fitState, setFitState] = useState<{
    key: string
    result: {
      modelUrl: string
      fitId: string
      bodyMeasurementsAvailable: boolean
      metrics: {
        applied_design?: GarmentDesign
        remaining_penetrations: number
        surface_intersections: number
        cloth_simulation?: {
          requested: boolean
          applied: boolean
          max_displacement_cm?: number
          reason?: string
        }
      }
    } | null
    error: string | null
  } | null>(null)
  const [fitAttempt, setFitAttempt] = useState(0)
  const [loadedGarmentUrl, setLoadedGarmentUrl] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [measurements, setMeasurements] = useState<MeasurementInputs>(defaultMeasurements)
  const [actualMeasurements, setActualMeasurements] = useState<Measurements | null>(null)
  const [bodyModelUrl, setBodyModelUrl] = useState('/avatar.glb')
  const [isBodyGenerating, setIsBodyGenerating] = useState(false)
  const [bodyError, setBodyError] = useState<string | null>(null)

  const [customTexture, setCustomTexture] = useState<string | null>(null)
  const [textureError, setTextureError] = useState<string | null>(null)

  const catalog = [
    { id: 'shirt', name: 'T-shirt' },
    { id: 'hoodie', name: 'Hoodie' },
    { id: 'jacket', name: 'Jacket' },
  ]

  const fitKey = bodyId ? bodyId + ':' + activeGarment + ':' + simulateCloth + ':' + fitAttempt + ':' + JSON.stringify(activeDesign) : null
  const currentState = fitState?.key === fitKey ? fitState : null
  const currentFit = currentState?.result
  const fitError = currentState?.error
  const isModelLoading = !!currentFit && loadedGarmentUrl !== currentFit.modelUrl
  const isFitting = (fitKey !== null && currentState === null) || isModelLoading

  const handleGarmentError = (path: string) => {
    setFitState(previous => previous?.result?.modelUrl === path
      ? { key: previous.key, result: null, error: 'Could not load fitted garment.' }
      : previous)
  }

  useEffect(() => {
    if (!bodyId || !fitKey) return
    const controller = new AbortController()

    const fit = async () => {
      try {
        const response = await fetch(apiBaseUrl + '/api/garment/fit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            body_id: bodyId,
            garment_id: activeGarment,
            simulate_cloth: simulateCloth,
            design: activeDesign,
          }),
          signal: controller.signal,
        })
        const data = await response.json()
        if (!response.ok) throw new Error(data?.detail?.message || data?.detail || 'Garment fitting failed')
        if (!controller.signal.aborted) {
          setFitState({
            key: fitKey,
            result: { modelUrl: apiBaseUrl + data.model_url, fitId: data.fit_id, bodyMeasurementsAvailable: data.tech_pack_body_available, metrics: data.fit_metrics },
            error: null,
          })
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          setFitState({
            key: fitKey,
            result: null,
            error: error instanceof Error ? error.message : 'Garment fitting failed',
          })
        }
      }
    }
    void fit()
    return () => controller.abort()
  }, [bodyId, activeGarment, simulateCloth, fitKey, activeDesign])

  useEffect(() => {
    return () => {
      if (customTexture) URL.revokeObjectURL(customTexture)
    }
  }, [customTexture])

  useEffect(() => {
    const controller = new AbortController()
    fetch(apiBaseUrl + '/api/design/status', { signal: controller.signal })
      .then(response => response.ok ? response.json() : null)
      .then(data => { if (data && !controller.signal.aborted) setDesignProvider(data.provider) })
      .catch(() => {})
    return () => controller.abort()
  }, [])

  const updateDesign = (design: GarmentDesign) => {
    if (JSON.stringify(design) === JSON.stringify(activeDesign)) return
    if (design.color !== activeDesign.color || design.pattern !== activeDesign.pattern) setCustomTexture(null)
    setDesigns(previous => ({ ...previous, [activeGarment]: design }))
  }

  const applyDesign = async () => {
    if (!designPrompt.trim() || isInterpreting || isFitting) return
    setIsInterpreting(true)
    setDesignError(null)
    setDesignResult(null)
    try {
      const response = await fetch(apiBaseUrl + '/api/design/interpret', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ garment_id: activeGarment, prompt: designPrompt, current_design: activeDesign }),
      })
      const data = await response.json()
      if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Design interpretation failed')
      const result = data as DesignResult
      setDesignProvider(result.provider)
      setDesignResult(result)
      if (result.changed) updateDesign(result.design)
    } catch (error) {
      setDesignError(error instanceof Error ? error.message : 'Design interpretation failed')
    } finally {
      setIsInterpreting(false)
    }
  }

  const handleGenerateBody = async () => {
    setBodyError(null)
    const payload = Object.fromEntries(
      measurementFields.map(({ key }) => [key, Number(measurements[key])])
    ) as Measurements
    const invalid = measurementFields.find(({ key, min, max }) =>
      !Number.isFinite(payload[key]) || payload[key] <= min || payload[key] >= max
    )
    if (invalid) {
      setBodyError(invalid.label + ' must be between ' + invalid.min + ' and ' + invalid.max + ' cm')
      return
    }
    setIsBodyGenerating(true)

    try {
      const response = await fetch(
        apiBaseUrl + '/api/body/generate',
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify(payload),
        }
      )

      const data = await response.json()

      if (!response.ok) {
        const detail = data?.detail
        const message = Array.isArray(detail)
          ? detail.map((error) => error.msg).join('; ')
          : typeof detail === 'string'
            ? detail
            : detail?.message
        throw new Error(message || 'Body generation failed')
      }

      const fullModelUrl =
        apiBaseUrl + data.model_url

      setBodyModelUrl(fullModelUrl)
      setBodyId(data.body_id)
      setActualMeasurements(data.actual_measurements ?? null)

      console.log(
        'VESTORA body generated:',
        data
      )
    } catch (error) {
      console.error(error)

      setBodyError(
        error instanceof Error
          ? error.message
          : 'Body generation failed'
      )
    } finally {
      setIsBodyGenerating(false)
    }
  }

  const handleImageUpload = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    if (!file) return
    setTextureError(null)
    if (!['image/png', 'image/jpeg'].includes(file.type) || file.size > 10 * 1024 * 1024) {
      setTextureError('Choose a PNG or JPEG image up to 10 MB.')
      return
    }
    setCustomTexture(URL.createObjectURL(file))
    event.target.value = ''
  }

  return (
    <div className="w-screen h-screen flex overflow-hidden font-['Plus_Jakarta_Sans','Inter',sans-serif] selection:bg-[#D8B4FE]/20">
      <div className="w-96 bg-[#0a0a0c] h-full flex flex-col border-r border-white/5 shadow-2xl z-10 text-white relative">
        <div className="absolute top-0 left-0 w-full h-32 bg-[#D8B4FE]/5 blur-[60px] pointer-events-none"></div>
        <div className="px-6 py-6 border-b border-white/5 relative z-10 flex items-center justify-between">
          <h2 className="text-xl font-bold tracking-tight flex items-center gap-2">
            Workspace v2.0 <span className="w-1.5 h-1.5 rounded-full bg-[#D8B4FE] animate-pulse"></span>
          </h2>
          <a href="/" className="text-xs text-gray-400 hover:text-white transition-colors">Home</a>
        </div>
        <div className="flex-1 overflow-y-auto custom-scrollbar px-6 py-4 space-y-8 relative z-10">
          <div>
            <h3 className="text-[11px] font-bold text-gray-500 mb-4 uppercase tracking-widest">Avatar Dimensions</h3>
            <div className="space-y-3">
              <input type="text" placeholder="Client Name" value={name} onChange={(e) => setName(e.target.value)} className="w-full bg-white/5 border border-white/10 px-4 py-3 rounded-2xl text-sm focus:outline-none focus:border-[#D8B4FE] transition-colors" />
              <div className="grid grid-cols-2 gap-3">
                {measurementFields.map(({ key, label, min, max }) => (
                  <label key={key} className="flex flex-col gap-1 text-xs text-gray-300">
                    {label} <span className="sr-only">in centimeters</span>
                    <div className="relative">
                      <input
                        type="number"
                        step="0.1"
                        min={min + 0.1}
                        max={max - 0.1}
                        required
                        value={measurements[key]}
                        onChange={(event) => setMeasurements(previous => ({
                          ...previous,
                          [key]: event.target.value,
                        }))}
                        className="w-full bg-white/5 border border-white/10 pl-3 pr-8 py-3 rounded-2xl text-sm text-white focus:outline-none focus:border-[#D8B4FE] transition-colors"
                      />
                      <span className="pointer-events-none absolute right-3 top-3 text-xs text-gray-500">cm</span>
                    </div>
                  </label>
                ))}
              </div>
              <button
  onClick={handleGenerateBody}
  disabled={isBodyGenerating}
  className="
    w-full
    mt-3
    bg-[#D8B4FE]
    text-[#1a1a1a]
    px-4
    py-3
    rounded-2xl
    text-sm
    font-bold
    transition-all
    hover:bg-[#e4c8ff]
    disabled:opacity-50
    disabled:cursor-not-allowed
  "
>
  {isBodyGenerating
    ? 'Generating Body...'
    : 'Generate Body'}
</button>

{bodyError && (
  <p className="text-xs text-red-400 mt-2">
    {bodyError}
  </p>
)}
              {actualMeasurements && (
                <div className="space-y-2 pt-2" aria-label="Generated body measurements">
                  <p className="text-xs font-semibold text-gray-300">Generated body (cm)</p>
                  <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs text-gray-400">
                    {measurementFields.map(({ key, label }) => (
                      <div key={key} className="flex justify-between gap-1">
                        <dt>{label}</dt>
                        <dd className="text-white">{actualMeasurements[key]?.toFixed(2)}</dd>
                      </div>
                    ))}
                  </dl>
                </div>
              )}
            </div>
          </div>

          <div>
            <h3 className="text-[11px] font-bold text-gray-500 mb-4 uppercase tracking-widest">Garment Library</h3>
            <div className="flex flex-col gap-2">
              {catalog.map((item) => (
                <button
                  key={item.id}
                  onClick={() => {
                    setActiveGarment(item.id)
                    setDesignResult(null)
                    setDesignError(null)
                    const nextDesign = designs[item.id]
                    if (nextDesign && (nextDesign.color || nextDesign.pattern !== 'original')) setCustomTexture(null)
                  }}
                  disabled={isFitting || isInterpreting}
                  className={`text-left px-5 py-4 rounded-2xl transition-all cursor-pointer font-medium text-sm flex items-center justify-between ${activeGarment === item.id ? 'bg-[#D8B4FE] text-[#1a1a1a] shadow-lg shadow-[#D8B4FE]/10' : 'bg-white/5 text-white hover:bg-white/10'}`}
                >
                  <span>{item.name}</span>
                  {activeGarment === item.id && <span className="w-2 h-2 rounded-full bg-[#1a1a1a]"></span>}
                </button>
              ))}
              <label className="flex items-center gap-3 py-2 text-xs text-gray-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={simulateCloth}
                  disabled={isFitting || isInterpreting}
                  onChange={event => setSimulateCloth(event.target.checked)}
                  className="accent-[#D8B4FE]"
                />
                <span>Fabric drape (preview)</span>
              </label>
              {!bodyId && (
                <p className="text-xs text-gray-400">Generate a body to fit the selected garment.</p>
              )}
              {isFitting && (
                <p role="status" className="text-xs text-purple-300">
                  {isModelLoading ? 'Loading fitted garment…' : simulateCloth ? 'Simulating fabric drape…' : 'Fitting garment to avatar…'}
                </p>
              )}
              {fitError && (
                <div role="alert" className="text-xs text-red-400 space-y-1">
                  <p>{fitError}</p>
                  <button className="underline" onClick={() => setFitAttempt(previous => previous + 1)}>Retry fitting</button>
                </div>
              )}
              {currentFit && !isModelLoading && (
                <div role="status" className="text-xs text-gray-300 space-y-1">
                  <p>{currentFit.metrics.remaining_penetrations > 0 || currentFit.metrics.surface_intersections > 0
                    ? 'Fitted — residual surface contacts remain.'
                    : 'Fitted to avatar.'}</p>
                  {currentFit.metrics.cloth_simulation?.requested && (
                    <p className={currentFit.metrics.cloth_simulation.applied ? 'text-purple-300' : 'text-amber-300'}>
                      {currentFit.metrics.cloth_simulation.applied
                        ? 'Fabric drape simulated.'
                        : 'Fabric drape unavailable. Geometric fit retained.'}
                    </p>
                  )}
                </div>
              )}
            </div>
          </div>

          <AIDesign design={activeDesign} provider={designProvider} prompt={designPrompt}
            onPromptChange={setDesignPrompt} onApply={applyDesign}
            onReset={() => { updateDesign(defaultDesign); setDesignResult(null); setDesignError(null) }}
            disabled={isInterpreting || isFitting} interpreting={isInterpreting}
            result={designResult} error={designError} />
          {currentFit?.metrics.applied_design && !isModelLoading && (
            <div className="text-xs text-amber-300 space-y-1" role="status">
              {Math.abs(currentFit.metrics.applied_design.length_delta_cm - activeDesign.length_delta_cm) > 0.05 &&
                <p>Hem limited to {currentFit.metrics.applied_design.length_delta_cm} cm for this avatar.</p>}
              {Math.abs(currentFit.metrics.applied_design.sleeve_delta_cm - activeDesign.sleeve_delta_cm) > 0.05 &&
                <p>Sleeve change limited to {currentFit.metrics.applied_design.sleeve_delta_cm} cm for this garment.</p>}
            </div>
          )}

          <TechPack apiBaseUrl={apiBaseUrl} fitId={currentFit?.fitId ?? null} garmentName={activeGarment}
            disabled={isFitting || isInterpreting || isBodyGenerating} customTexture={customTexture}
            bodyMeasurementsAvailable={currentFit?.bodyMeasurementsAvailable ?? false} />

          {/* Fabric texture preview */}
          <div className="bg-white/5 border border-white/10 p-5 rounded-2xl space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-[11px] font-bold text-[#D8B4FE] uppercase tracking-widest flex items-center gap-2">
                <svg className="w-3.5 h-3.5 text-[#D8B4FE]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19.428 15.428a2 2 0 00-1.022-.547l-2.387-.477a6 6 0 00-3.86.517l-.318.158a6 6 0 01-3.86.517L6.05 15.21a2 2 0 00-1.806.547M8 4h8l-1 1v5.172a2 2 0 00.586 1.414l5 5c1.26 1.26.367 3.414-1.415 3.414H4.828c-1.782 0-2.674-2.154-1.414-3.414l5-5A2 2 0 009 10.172V5L8 4z" />
                </svg>
                Fabric Texture Preview
              </h3>
            </div>

              <div className="space-y-3">
                <label className="border-2 border-dashed border-white/20 hover:border-[#D8B4FE] rounded-xl p-4 flex flex-col items-center justify-center cursor-pointer transition-colors group bg-black/20">
                  <svg className="w-8 h-8 text-gray-400 group-hover:text-[#D8B4FE] mb-2 transition-colors" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14m-6-6h.01M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z" />
                  </svg>
                  <span className="text-xs font-semibold text-gray-300 group-hover:text-white">Upload Fabric Texture</span>
                  <span className="text-[10px] text-gray-500 mt-1">PNG, JPG up to 10MB</span>
                  <input type="file" accept="image/png,image/jpeg" onChange={handleImageUpload} className="hidden" />
                </label>

                {customTexture && (
                  <div className="flex items-center justify-between bg-white/5 p-2 rounded-xl border border-white/10">
                    <div className="flex items-center gap-2">
                      <img src={customTexture} alt="Custom Texture" className="w-10 h-10 object-cover rounded-lg border border-white/20" />
                      <div>
                        <p className="text-xs font-semibold text-white">Texture selected</p>
                        <p className="text-[10px] text-gray-400">Applied to fitted garments</p>
                      </div>
                    </div>
                    <button
                      onClick={() => setCustomTexture(null)}
                      className="text-[11px] text-red-400 hover:text-red-300 px-2 py-1 rounded bg-red-500/10 transition-colors cursor-pointer"
                    >
                      Reset
                    </button>
                  </div>
                )}
                {textureError && <p role="alert" className="text-xs text-red-400">{textureError}</p>}
              </div>
          </div>
        </div>
      </div>

      <div className="flex-1 relative bg-[#1c1c1c]">
        <Canvas
  camera={{
    position: [0, 0.05, 3.2],
    fov: 35
  }}
>
          <ambientLight intensity={0.7} />
          <directionalLight position={[5, 5, 5]} intensity={1.5} />
          <Suspense fallback={<Loader />}>
            <GeneratedBodyModel
              modelPath={bodyModelUrl}
              garmentPath={currentFit?.modelUrl ?? null}
              customTexture={customTexture}
              onGarmentReady={setLoadedGarmentUrl}
              onGarmentError={handleGarmentError}
            />
          </Suspense>
          <OrbitControls
  makeDefault
  target={[0, 0, 0]}
  enablePan={false}
  minDistance={1.8}
  maxDistance={6}
/>
        </Canvas>
      </div>
    </div>
  )
}

export default function App() {
  return (
    <Router>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/app" element={<DressingRoom />} />
      </Routes>
    </Router>
  )
}
