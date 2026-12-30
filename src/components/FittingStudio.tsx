import StudioAvatar from './StudioAvatar'
import { renderPhoto } from './photoRender'
import type { RootState } from '@react-three/fiber'
import React, { Suspense, useState, useEffect } from 'react'
import { Canvas, useThree } from '@react-three/fiber'
import { useProgress, OrbitControls, useGLTF } from '@react-three/drei'
import * as THREE from 'three'
import { clearanceMaterial, gapBands, fabric, weave } from './studioMaterials'

function FittedGarmentModel({ modelPath, kind, customTexture, onReady, heat }: {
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
    clone.traverse(object => {
      if (object instanceof THREE.Mesh) {
        object.castShadow = object.receiveShadow = true
        const finish = (source: THREE.Material) => heat && object.geometry.hasAttribute('_gap_mm')
          ? clearanceMaterial(kind) : fabric(source, kind, relief)
        object.material = Array.isArray(object.material)
          ? object.material.map(finish)
          : finish(object.material)
      }
    })
    return clone
  }, [scene, kind, relief, heat])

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
  const { camera, size, invalidate } = useThree()
  React.useLayoutEffect(() => {
    if (!controls.current || !(camera instanceof THREE.PerspectiveCamera)) return
    const { view } = pose
    const detail = view === 'Detail'
    const aspect = size.width / size.height
    const portrait = view === 'Portrait'
    const frame = portrait ? Math.max(0.614, 0.44 / aspect) * height : detail ? Math.max(0.49, 0.38 / aspect) * height
      : Math.max(height * (size.height < 550 ? 1.46 : 1.24), width * 1.14 / aspect)
    const distance = frame / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)))
    const y = portrait ? height * 0.249 : detail ? height * 0.177 : 0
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
  tone, pose, heat }: StudioProps & { heat: boolean, tone: string, pose: Pose }) {
  const { scene } = useGLTF(modelPath)
  const { offset, height, width } = React.useMemo(() => {
    const box = new THREE.Box3().setFromObject(scene, true)
    const size = box.getSize(new THREE.Vector3())
    return { offset: box.getCenter(new THREE.Vector3()).negate(), height: size.y, width: size.x }
  }, [scene])
  return (
    <>
      <CameraRig pose={pose} height={height} width={width} />
      {/* A single translation keeps both GLBs registered in world metres. */}
      <group position={offset}>
        <StudioAvatar source={scene} tone={tone} height={height} />
        {garmentPath && (
          <GarmentLoadBoundary key={garmentPath} onError={() => onGarmentError(garmentPath)}>
            <Suspense fallback={null}>
              <FittedGarmentModel heat={heat} modelPath={garmentPath} kind={kind}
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
  const [heat, setHeat] = useState(false)
  const [a, b, c] = gapBands(props.kind)
  const [tone, setTone] = useState(tones.Amber)
  const [pose, setPose] = useState<Pose>({ view: 'Front' })

  return (
    <section aria-label="3D fitting studio" className="relative min-h-0 min-w-0 flex-1"
      style={{ background: 'radial-gradient(ellipse at 48% 39%, #eeeae6, #ccc9ca 62%, #a9a7ae)' }}>
      <Canvas onCreated={setRoot} camera={{ fov: 31, near: 0.03, far: 40 }} dpr={[1, 1.75]}
        frameloop="demand" shadows="percentage" gl={{ antialias: true }}>
        <hemisphereLight args={['#fffaf4', '#d7d4d2', 1.25]} />
        <directionalLight name="Softbox" castShadow position={[-3, 5, 4]} intensity={2.45} color="#fff4e9"
          shadow-mapSize={[1024, 1024]} shadow-radius={5} shadow-normalBias={0.004}
          shadow-bias={-0.00015} shadow-camera-left={-1.45} shadow-camera-right={1.45}
          shadow-camera-top={1.45} shadow-camera-bottom={-1.45} shadow-camera-far={12} />
        <directionalLight name="Bounce" position={[4, 1, 2]} color="#e2eeff" intensity={0.72} />
        <directionalLight position={[2, 3, -4]} color="#fff9f2" intensity={1.55} />
        <Suspense fallback={null}>
          <Model heat={heat} {...props} tone={tone} pose={pose} />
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
      {(stage || loading) && <Progress label={stage ?? 'Loading model'} />}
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
        <PhotoMode key={[props.garmentPath, tone, original, expanded].join(':')} root={root} kind={props.kind} />
      )}
    </section>
  )
}

function PhotoMode({ root, kind }: { root: RootState, kind: string }) {
  const [photo, setPhoto] = useState(false)
  return photo
    ? <PhotoPanel root={root} kind={kind} close={() => setPhoto(false)} />
    : <button type="button" onClick={() => setPhoto(true)}
      className="absolute right-3 top-18 cursor-pointer rounded-full bg-zinc-900 px-4 py-2 text-xs font-semibold text-white shadow-sm">
      Photo render
    </button>
}

function PhotoPanel({ root, kind, close }: { root: RootState, kind: string, close: () => void }) {
  const [progress, setProgress] = useState(0)
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  useEffect(() => {
    const control = new AbortController()
    let src = ''
    const camera = root.camera
    if (!(camera instanceof THREE.PerspectiveCamera)) return
    renderPhoto({ renderer: root.gl, scene: root.scene, camera, signal: control.signal, progress: setProgress })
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
  }, [root])
  return <section aria-label="Photo studio" className="absolute inset-0 z-10 bg-[#e6e3dd] text-zinc-900 grid place-items-center">
    {url ? <img src={url} className="absolute inset-0 size-full object-contain" alt="Studio render of the fitted garment" />
      : error ? <p role="alert" className="px-6 text-sm">{error}</p>
      : <div className="text-center text-sm">
        <p className="font-semibold">Rendering on this device · {progress}%</p>
        <progress className="mt-3 accent-zinc-800" value={progress} max={100} />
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
