import { armRig, relax, hemWall, fastener, type Rig } from './relaxedPose'
import StudioAvatar from './StudioAvatar'
import { lighting, renderPhoto, type LightPreset } from './photoRender'
import type { RootState } from '@react-three/fiber'
import React, { Suspense, useState, useEffect } from 'react'
import { Canvas, useThree } from '@react-three/fiber'
import { useProgress, OrbitControls, useGLTF } from '@react-three/drei'
import * as THREE from 'three'
import { clearanceMaterial, gapBands, fabric, weave } from './studioMaterials'

function FittedGarmentModel({ modelPath, kind, customTexture, onReady, heat, rig }: {
  rig: Rig | null
  heat: boolean
  kind: string
  modelPath: string
  customTexture: string | null
  onReady: (path: string) => void
}) {
  const { scene } = useGLTF(modelPath)
  const invalidate = useThree(state => state.invalidate)
  const relief = React.useMemo(() => kind === 'jacket' ? null : weave(kind === 'hoodie'), [kind])
  useEffect(() => () => relief?.dispose(), [relief])
  const garment = React.useMemo(() => {
    const clone = scene.clone(true)
    const outer: THREE.Mesh[] = []
    const panels: THREE.Mesh[] = []
    clone.traverse(object => {
      if (object instanceof THREE.Mesh) {
        if (!heat) panels.push(object)
        if (rig) object.geometry = relax(object.geometry, rig)
        if (!rig && !heat) {
          // Keep custom attributes bound in inspection pose too.
          object.geometry = object.geometry.clone()
          object.geometry.setAttribute('cuff', new THREE.BufferAttribute(
            new Float32Array(object.geometry.getAttribute('position').count), 1))
        }
        if (!heat && kind === 'jacket' && object.name.endsWith('001')) outer.push(object)
        object.castShadow = object.receiveShadow = true
        const finish = (source: THREE.Material) => heat && object.geometry.hasAttribute('_gap_mm')
          ? clearanceMaterial(kind) : fabric(source, kind, relief)
        object.material = Array.isArray(object.material)
          ? object.material.map(finish)
          : finish(object.material)
      }
    })
    for (const panel of panels) {
      const edge = hemWall(panel.geometry, kind === 'shirt' ? .0008 : kind === 'hoodie' ? .0024 : .0016)
      if (!edge) continue
      const base = Array.isArray(panel.material) ? panel.material[0] : panel.material
      if (!(base instanceof THREE.MeshStandardMaterial)) { edge.dispose(); continue }
      const binding = new THREE.MeshStandardMaterial({
        color: base.color.clone().multiplyScalar(.72), roughness: .87, side: THREE.DoubleSide,
      })
      const hem = new THREE.Mesh(edge, binding)
      hem.name = 'Hem'
      panel.add(hem)
    }
    for (const panel of outer) panel.add(fastener(panel.geometry, rig))
    return clone
  }, [scene, kind, relief, heat, rig])

  useEffect(() => {
    return () => {
      garment.traverse(object => {
        if (!(object instanceof THREE.Mesh)) return
        if (!heat) object.geometry.dispose()
        if (object instanceof THREE.InstancedMesh) object.dispose()
        const materials = Array.isArray(object.material) ? object.material : [object.material]
        materials.forEach(material => material.dispose())
      })
    }
  }, [garment, heat])

  useEffect(() => {
    if (!customTexture || heat) return
    let cancelled = false
    const restored: Array<{ material: THREE.MeshStandardMaterial, map: THREE.Texture | null }> = []
    const texture = new THREE.TextureLoader().load(customTexture, loaded => {
      if (cancelled) return
      loaded.colorSpace = THREE.SRGBColorSpace
      loaded.flipY = false
      loaded.anisotropy = 4
      invalidate()
      garment.traverse(object => {
        if (!(object instanceof THREE.Mesh)) return
        const materials = Array.isArray(object.material) ? object.material : [object.material]
        materials.forEach(material => {
          if (object.name === 'Hem' || object instanceof THREE.InstancedMesh || !(material instanceof THREE.MeshStandardMaterial)) return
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
      invalidate()
    }
  }, [garment, customTexture, invalidate, heat])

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

type StudioProps = {
  modelPath: string
  garmentPath: string | null
  kind: string
  customTexture: string | null
  onGarmentReady: (path: string) => void
  onGarmentError: (path: string) => void
}

const views = ['Front', 'Side', 'Back', 'Portrait', 'Detail'] as const
type View = typeof views[number]
const tones = { Sand: '#e6b89a', Amber: '#bb805f', Umber: '#764837' }

type Pose = { view: View }

function CameraRig({ pose, height, width }: { pose: Pose, height: number, width: number }) {
  const controls = React.useRef<React.ComponentRef<typeof OrbitControls>>(null)
  const { camera, size, invalidate, setDpr, viewport, gl } = useThree()
  const quality = Math.min(viewport.initialDpr, 1.5)
  useEffect(() => {
    const element = gl.domElement
    const moving = () => { gl.shadowMap.autoUpdate = false; setDpr(Math.max(.5, quality * .56)) }
    const restore = () => { gl.shadowMap.autoUpdate = true; setDpr(quality) }
    element.addEventListener('pointerdown', moving)
    window.addEventListener('blur', restore)
    window.addEventListener('pointerup', restore)
    window.addEventListener('pointercancel', restore)
    return () => {
      element.removeEventListener('pointerdown', moving)
      gl.shadowMap.autoUpdate = true
      window.removeEventListener('blur', restore)
      window.removeEventListener('pointerup', restore)
      window.removeEventListener('pointercancel', restore)
    }
  }, [quality, gl, setDpr])
  React.useLayoutEffect(() => {
    if (!controls.current || !(camera instanceof THREE.PerspectiveCamera)) return
    const { view } = pose
    const detail = view === 'Detail'
    const aspect = size.width / size.height
    const portrait = view === 'Portrait'
    const frame = portrait ? Math.max(.75 * height, width * 1.12 / aspect) : detail ? Math.max(0.49, 0.38 / aspect) * height
      : Math.max(height * (size.height < 550 ? 1.46 : 1.24), width * 1.14 / aspect)
    const distance = frame / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)))
    const y = portrait ? height * 0.166 : detail ? height * 0.177 : 0
    controls.current.target.set(0, y, 0)
    camera.position.set(view === 'Side' ? distance : portrait ? distance * 0.18 : 0, y + height * (portrait ? 0.032 : 0.06),
      view === 'Side' ? 0 : view === 'Back' ? -distance : distance)
    controls.current.update()
    invalidate()
  }, [pose, camera, size, height, width, invalidate])
  return <OrbitControls ref={controls} makeDefault enablePan={false}
    minDistance={height * 0.48} maxDistance={height * 9}
    minPolarAngle={0.42} maxPolarAngle={Math.PI * 0.62} />
}

function Model({ modelPath, garmentPath, customTexture, kind, onGarmentReady, onGarmentError,
  tone, pose, heat, relaxed }: StudioProps & { relaxed: boolean, heat: boolean, tone: string, pose: Pose }) {
  const { scene } = useGLTF(modelPath)
  const rig = React.useMemo(() => relaxed && !heat ? armRig(scene) : null, [scene, relaxed, heat])
  const avatar = React.useMemo(() => {
    if (!rig) return scene
    const copy = scene.clone(true)
    const mesh = copy.getObjectByProperty('isMesh', true) as THREE.Mesh
    const rest = mesh.geometry.getAttribute('position')
    mesh.geometry = relax(mesh.geometry, rig)
    mesh.geometry.setAttribute('restPosition', rest)
    return copy
  }, [scene, rig])
  useEffect(() => () => {
    if (avatar !== scene) (avatar.getObjectByProperty('isMesh', true) as THREE.Mesh).geometry.dispose()
  }, [avatar, scene])
  const { offset, height, width } = React.useMemo(() => {
    const box = new THREE.Box3().setFromObject(scene, true)
    const size = box.getSize(new THREE.Vector3())
    return { offset: box.getCenter(new THREE.Vector3()).negate(), height: size.y, width: size.x }
  }, [scene])
  return (
    <>
      <CameraRig pose={pose} height={height} width={rig ? width * .78 : width} />
      {/* A single translation keeps both GLBs registered in world metres. */}
      <group position={offset}>
        <StudioAvatar source={avatar} tone={tone} height={height} />
        {garmentPath && (
          <GarmentLoadBoundary key={garmentPath} onError={() => onGarmentError(garmentPath)}>
            <Suspense fallback={null}>
              <FittedGarmentModel rig={rig} heat={heat} modelPath={garmentPath} kind={kind}
                customTexture={customTexture} onReady={onGarmentReady} />
            </Suspense>
          </GarmentLoadBoundary>
        )}
      </group>
      <mesh name="Floor" receiveShadow position={[0, -height / 2 - 0.017, 0]} rotation={[-Math.PI / 2, 0, 0]}>
        <planeGeometry args={[12, 12]} />
        <shadowMaterial transparent opacity={0.27} />
      </mesh>
    </>
  )
}

function Progress({ label }: { label: string }) {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const timer = window.setInterval(() => setSeconds(s => s + 1), 1000)
    return () => window.clearInterval(timer)
  }, [])
  return <div className="absolute top-16 left-3 text-xs text-white bg-zinc-900/90 rounded-xl px-3 py-2 pointer-events-none">
    <span role="status">{label}</span> · {seconds}s
    <progress aria-label={label} className="block w-full h-1 mt-1 accent-purple-300" />
  </div>
}

type Tools = {
  expanded: boolean
  onExpand: () => void
  compare?: () => void
  original: boolean
  stage: string | null
}

export default function FittingStudio({ expanded, onExpand, compare, original, stage, ...props }: StudioProps & Tools) {
  const [root, setRoot] = useState<RootState | null>(null)
  const loading = useProgress(state => state.active)
  const [relaxed, setRelaxed] = useState(true)
  const [heat, setHeat] = useState(false)
  const [a, b, c] = gapBands(props.kind)
  const [tone, setTone] = useState(tones.Amber)
  const [pose, setPose] = useState<Pose>({ view: 'Front' })

  return (
    <section aria-label="3D fitting studio" className="relative min-h-0 min-w-0 flex-1"
      style={{ background: 'radial-gradient(ellipse at 48% 39%, #eeeae6, #ccc9ca 62%, #a9a7ae)' }}>
      <Canvas onCreated={setRoot} camera={{ fov: 24, near: 0.03, far: 40 }} dpr={[1, 1.5]}
        frameloop="demand" shadows="percentage" gl={{ antialias: true }}>
        <hemisphereLight args={['#fffaf4', '#d7d4d2', 1.25]} />
        <directionalLight name="Softbox" castShadow position={[-3, 5, 4]} intensity={2.45} color="#fff4e9"
          shadow-mapSize={[1024, 1024]} shadow-radius={5} shadow-normalBias={0.004}
          shadow-bias={-0.00015} shadow-camera-left={-1.45} shadow-camera-right={1.45}
          shadow-camera-top={1.45} shadow-camera-bottom={-1.45} shadow-camera-far={12} />
        <directionalLight name="Bounce" position={[4, 1, 2]} color="#e2eeff" intensity={0.72} />
        <directionalLight position={[2, 3, -4]} color="#fff9f2" intensity={1.55} />
        <Suspense fallback={null}>
          <Model relaxed={relaxed} heat={heat} {...props} tone={tone} pose={pose} />
        </Suspense>
      </Canvas>
      <div className="absolute top-4 left-3 flex gap-1 text-xs font-semibold text-zinc-900">
        <button className="cursor-pointer bg-white/90 rounded-full p-3" onClick={onExpand}>
          {expanded ? 'Exit full screen' : 'Full screen'}
        </button>
        {compare && <button className="cursor-pointer bg-white/90 rounded-full p-3" onClick={compare}>
          {original ? 'Show after' : 'Show before'}
        </button>}
      </div>
      {props.garmentPath && <div className="absolute top-18 left-3 text-xs text-zinc-900">
        <button type="button" aria-pressed={heat} onClick={() => setHeat(!heat)}
          className="rounded-full px-3 py-2 bg-white/95 font-semibold cursor-pointer aria-pressed:bg-zinc-900 aria-pressed:text-white">
          Fit map
        </button>
        {heat && <div className="mt-1 rounded-xl p-2 bg-white/95 shadow-sm">
          <strong>Body gap · mm</strong>
          <div><span className="text-red-600">●</span> &lt;{a} near</div>
          <div><span className="text-orange-500">●</span> {a}–{b} close</div>
          <div><span className="text-green-600">●</span> {b}–{c} regular</div>
          <div><span className="text-blue-600">●</span> ≥{c} loose</div>
        </div>}
      </div>}
      {props.garmentPath && !heat && <button type="button" aria-pressed={relaxed}
        className="absolute bottom-16 left-3 rounded-full bg-white/90 text-zinc-900 text-xs font-semibold p-3 cursor-pointer"
        onClick={() => setRelaxed(value => !value)}>{relaxed ? 'Fit pose' : 'Relax arms'}</button>}
      {(stage || loading) && <Progress label={stage ?? 'Loading model'} />}
      <a href="/studio/NOTICE.txt" target="_blank" rel="noreferrer"
        className="absolute bottom-1 right-2 rounded bg-white/80 px-1 text-[10px] text-zinc-700">
        Scan · Lee Perry-Smith · CC BY 3.0
      </a>
      <div role="group" aria-label="Avatar tone"
        className="absolute top-4 right-2 flex gap-1 md:gap-2 rounded-full bg-white/80 p-2 shadow-sm">
        {Object.entries(tones).map(([label, value]) => (
          <button key={label} type="button" aria-label={label} title={label} aria-pressed={tone === value}
            className="size-6 cursor-pointer rounded-full aria-pressed:ring-1 ring-offset-2 ring-black"
            style={{ background: value }} onClick={() => setTone(value)} />
        ))}
      </div>
      <div role="group" aria-label="Camera view"
        className="absolute bottom-4 left-1/2 -translate-x-1/2 flex rounded-full p-1 bg-white/85 shadow-md">
        {views.map(view => (
          <button key={view} type="button" aria-pressed={pose.view === view}
            className="cursor-pointer rounded-full px-2 md:px-3 py-2 text-xs font-semibold text-zinc-700 aria-pressed:bg-zinc-900 aria-pressed:text-white"
            onClick={() => setPose({ view })}>{view}</button>
        ))}
      </div>
      {root && !heat && !stage && !loading && props.garmentPath && (
        <PhotoMode key={[props.garmentPath, tone, original, expanded, relaxed].join(':')} root={root} kind={props.kind} />
      )}
    </section>
  )
}

function PhotoMode({ root, kind }: { root: RootState, kind: string }) {
  const [preset, setPreset] = useState<LightPreset>('Studio')
  const [ultra, setUltra] = useState(false)
  const [photo, setPhoto] = useState(false)
  return photo
    ? <PhotoPanel preset={preset} ultra={ultra} root={root} kind={kind} close={() => setPhoto(false)} />
    : <div className="absolute right-3 top-18 flex flex-col items-end gap-1 text-xs text-zinc-900">
      <button type="button" onClick={() => setPhoto(true)}
      className="cursor-pointer rounded-full bg-zinc-900 px-4 py-2 text-xs font-semibold text-white shadow-sm">
      Photo render
      </button>
      <select aria-label="Photo lighting" className="rounded-full bg-white/95 p-2"
        value={preset} onChange={e => setPreset(e.target.value as LightPreset)}>
        {Object.keys(lighting).map(name => <option key={name}>{name}</option>)}
      </select>
      {root.gl.capabilities.maxTextureSize >= 4096 && root.gl.domElement.clientWidth >= 640 &&
        <label className="flex gap-1 rounded-full bg-white/95 px-3 py-2" title="High memory usage, slower export">
          <input type="checkbox" checked={ultra} onChange={e => setUltra(e.target.checked)} /> 4K
        </label>}
    </div>
}

function PhotoPanel({ root, kind, close, preset, ultra }: { preset: LightPreset, ultra: boolean, root: RootState, kind: string, close: () => void }) {
  const [progress, setProgress] = useState(0)
  const [reference, setReference] = useState('')
  const [alignment, setAlignment] = useState({ x: 0, y: 0, zoom: 100 })
  const [opacity, setOpacity] = useState(50)
  useEffect(() => () => { if (reference) URL.revokeObjectURL(reference) }, [reference])
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  useEffect(() => {
    const control = new AbortController()
    let src = ''
    const camera = root.camera
    if (!(camera instanceof THREE.PerspectiveCamera)) return
    renderPhoto({ preset, ultra, renderer: root.gl, scene: root.scene, camera, signal: control.signal, progress: setProgress })
      .then(blob => {
        if (control.signal.aborted) return
        src = URL.createObjectURL(blob)
        setUrl(src)
      }).catch(reason => {
        if (!control.signal.aborted) setError(reason.message || 'Could not render this view.')
      })
    return () => {
      control.abort()
      if (src) URL.revokeObjectURL(src)
    }
  }, [root, preset, ultra])
  return <section aria-label="Photo studio" className="absolute inset-0 z-10 bg-[#e6e3dd] text-zinc-900 grid place-items-center">
    {url ? <img src={url} className="absolute inset-0 size-full object-contain" alt="Studio render of the fitted garment" />
      : error ? <p role="alert" className="px-6 text-sm">{error}</p>
      : <div className="text-center text-sm">
        <p className="font-semibold">Rendering on this device · {progress}%</p>
        <progress className="mt-3 accent-zinc-800" value={progress} max={100} />
      </div>}
    {url && reference && <img src={reference} style={{ opacity: opacity/100,
      transform: `translate(${alignment.x}%, ${alignment.y}%) scale(${alignment.zoom/100})` }}
      className="absolute inset-0 size-full object-contain" alt="Local reference" />}
    {url && <div className="absolute bottom-4 flex flex-wrap items-center justify-center gap-3 bg-white rounded-xl px-3 py-2 text-xs">
      <label className="cursor-pointer">Compare photo · local only
        <input type="file" className="sr-only" accept="image/png,image/jpeg,image/webp" onChange={event => {
          const file = event.target.files?.[0]
          if (file) {
            setAlignment({ x: 0, y: 0, zoom: 100 })
            setReference(URL.createObjectURL(file))
          }
          event.target.value = ''
        }}/>
      </label>
      {reference && <>
        <input type="range" aria-label="Reference opacity" value={opacity} onChange={e => setOpacity(+e.target.value)}/>
        {(['x', 'y', 'zoom'] as const).map(axis => <label className="flex items-center gap-1" key={axis}>
          {axis.toUpperCase()}
          <input aria-label={'Reference ' + axis} type="range" className="w-20" value={alignment[axis]}
            min={axis === 'zoom' ? 40 : -50} max={axis === 'zoom' ? 220 : 50}
            onChange={e => setAlignment(prev => ({ ...prev, [axis]: Number(e.target.value) }))} />
        </label>)}
        <button onClick={() => setReference('')}>Remove</button>
      </>}
    </div>}
    <button onClick={close} className="absolute left-3 top-4 cursor-pointer rounded-full bg-white px-4 py-3 text-xs font-semibold">
      {url || error ? 'Interactive 3D' : 'Cancel'}
    </button>
    {url && <a href={url} download={`Vestora-${kind}.png`}
      className="absolute right-3 top-4 rounded-full bg-zinc-900 px-4 py-3 text-xs font-semibold text-white">
      Save PNG
    </a>}
  </section>
}
