import studioProbe from './studioProbe.json'
import * as THREE from 'three'
import { FullScreenQuad } from 'three/addons/postprocessing/Pass.js'

export const lighting = {
  Studio: { background: '#e6e3dd', key: '#fff4e9', power: 2.4, sky: .78, fill: 1.34, rim: 1.05, spread: 1.7 },
  Daylight: { background: '#dae5eb', key: '#ffecd3', power: 2.9, sky: 1.1, fill: .92, rim: .55, spread: 2.4 },
  Editorial: { background: '#665d5c', key: '#ffddbd', power: 3.25, sky: .36, fill: .42, rim: 2.25, spread: .7 },
}
export type LightPreset = keyof typeof lighting
export type PhotoOptions = {
  renderer: THREE.WebGLRenderer
  scene: THREE.Scene
  camera: THREE.PerspectiveCamera
  signal: AbortSignal
  preset: LightPreset
  ultra: boolean
  progress: (value: number) => void
}

// Average shadowed area-light samples in linear RGB, then convert to sRGB once.
// The live canvas, camera, materials and their cached textures stay untouched.
export async function renderPhoto({ renderer, scene, camera, signal, progress, preset, ultra }: PhotoOptions) {
  if (!renderer.extensions.has('EXT_color_buffer_float')) {
    throw new Error('Photo mode requires WebGL 2 floating point targets. Try another browser.')
  }
  const mobile = renderer.domElement.clientWidth < 640
  const style = lighting[preset]
  const samples = ultra ? 8 : mobile ? 4 : 6
  const size = ultra ? 3840 : mobile ? 1024 : 1600
  const view = camera.clone()
  const fullWidth = Math.max(1, Math.round(size * Math.min(1, view.aspect)))
  const fullHeight = Math.max(1, Math.round(size * Math.min(1, 1 / view.aspect)))
  // Bound render-target memory on 4K exports. Only the 2D canvas is full size.
  const width = Math.min(1920, fullWidth), height = Math.min(1920, fullHeight)
  const columns = Math.ceil(fullWidth / width), rows = Math.ceil(fullHeight / height)
  const canvas = document.createElement('canvas')
  canvas.width = fullWidth
  canvas.height = fullHeight
  const context = canvas.getContext('2d')
  if (!context) throw new Error('Insufficient memory to export the image.')
  const studio = scene.clone(true)
  studio.background = new THREE.Color(style.background)
  // Orient the seamless backdrop to the selected view (including the rear).
  const facing = view.getWorldDirection(new THREE.Vector3()).setY(0).normalize()
  const ground = studio.getObjectByName('Floor')
  const wall = new THREE.Mesh(new THREE.PlaneGeometry(12, 8),
    new THREE.ShadowMaterial({ color: 0x40372d, opacity: 0.13 }))
  wall.receiveShadow = true
  wall.position.copy(facing).multiplyScalar(0.68)
  wall.position.y = 4 + (ground?.position.y ?? -0.9)
  wall.lookAt(0, wall.position.y, 0)
  studio.add(wall)
  // Sample the large fill source independently to darken occluded folds.
  const fill = studio.getObjectByName('Bounce') as THREE.DirectionalLight
  fill.castShadow = true
  fill.intensity = style.fill
  fill.shadow.mapSize.setScalar(1024)
  fill.shadow.bias = -0.00015
  fill.shadow.normalBias = 0.002
  Object.assign(fill.shadow.camera, { left: -1.5, right: 1.5, top: 1.5, bottom: -1.5 })
  fill.shadow.camera.updateProjectionMatrix()
  studio.traverse(o => {
    if (o instanceof THREE.HemisphereLight) o.intensity = style.sky
  })
  const key = studio.getObjectByName('Softbox') as THREE.DirectionalLight
  key.color.set(style.key)
  key.intensity = style.power
  const origin = facing.clone().multiplyScalar(-4).add(new THREE.Vector3(3*facing.z, 4, -3*facing.x))
  const rim = new THREE.DirectionalLight('#fff3e5', style.rim)
  rim.position.copy(facing).multiplyScalar(3).add(new THREE.Vector3(-2*facing.z, 3, 2*facing.x))
  studio.add(rim)
  // Never share the live renderer's shadow targets.
  key.shadow = new THREE.DirectionalLight().shadow
  Object.assign(key.shadow.camera, { left: -1.45, right: 1.45, top: 1.5, bottom: -1.5, near: 0.1, far: 12 })
  key.shadow.camera.updateProjectionMatrix()
  key.shadow.mapSize.setScalar(mobile ? 768 : 1536)
  key.shadow.normalBias = 0.002
  key.shadow.bias = -0.0001
  key.shadow.radius = 2
  const sample = new THREE.WebGLRenderTarget(width, height, { type: THREE.HalfFloatType })
  const sum = new THREE.WebGLRenderTarget(width, height, { type: THREE.HalfFloatType, depthBuffer: false })
  const output = new THREE.WebGLRenderTarget(width, height, { depthBuffer: false, colorSpace: THREE.SRGBColorSpace })
  const blend = new THREE.ShaderMaterial({
    uniforms: { frame: { value: sample.texture }, weight: { value: 1 / samples } },
    transparent: true, blending: THREE.AdditiveBlending, depthTest: false, depthWrite: false,
    vertexShader: 'varying vec2 st; void main(){st=uv; gl_Position=vec4(position.xy,0.,1.);}',
    fragmentShader: `
      varying vec2 st;
      uniform sampler2D frame;
      uniform float weight;
      void main(){gl_FragColor=vec4(texture2D(frame,st).rgb*weight,1.);}
    `,
  })
  const finish = new THREE.ShaderMaterial({
    uniforms: { frame: { value: sum.texture }, tile: { value: new THREE.Vector4() } },
    depthTest: false, toneMapped: false, vertexShader: blend.vertexShader,
    fragmentShader: `
      varying vec2 st;
      uniform vec4 tile;
      uniform sampler2D frame;
      void main() {
        vec3 rgb = texture2D(frame, st).rgb;
        // Soft shoulder keeps detail in bright cotton and pale skin.
        vec3 high = max(rgb - 0.58, 0.0);
        rgb = min(rgb, 0.58) + 0.42 * (1.0 - exp(-high / 0.42));
        vec2 d = st * tile.xy + tile.zw - vec2(0.45, 0.56);
        gl_FragColor = vec4(rgb * (1.0 - 0.36 * dot(d, d)), 1.0);
        #include <colorspace_fragment>
      }`,
  })
  const quad = new FullScreenQuad(blend)
  try {
    // Solid-angle weighted, second-order spherical harmonics of Studio Small 08.
    // No HDR decoding, PMREM compilation or extra texture allocation on mobile.
    const sh = new THREE.SphericalHarmonics3().fromArray(studioProbe)
    studio.add(new THREE.LightProbe(sh, preset === 'Editorial' ? .12 : .23))
    signal.throwIfAborted()
    const pixels = new Uint8Array(width * height * 4)
    const image = context.createImageData(width, height)
    for (let part = 0; part < rows * columns; part++) {
      quad.material = blend
      const left = part % columns * width, top = Math.floor(part / columns) * height
      finish.uniforms.tile.value.set(width/fullWidth, height/fullHeight, left/fullWidth, 1-(top+height)/fullHeight)
      for (let i = 0; i < samples; i++) {
        await new Promise<void>(resolve => requestAnimationFrame(() => resolve()))
        signal.throwIfAborted()
        if (renderer.getContext().isContextLost()) throw new Error('Graphics context lost. Please reload.')
        const angle = i * 2.399963
        const radius = Math.sqrt(((i * 7) % samples + 0.5) / samples)
        const u = radius * Math.cos(angle), v = radius * Math.sin(angle)
        key.position.copy(origin).addScaledVector(new THREE.Vector3(0.8, 0, 0.6), u * style.spread)
        key.position.y += v * style.spread
        const phi = (i + 0.5) * 2 * Math.PI / samples
        fill.position.set(4 * Math.cos(phi), 0.3 + 4 * radius, 4 * Math.sin(phi))
        view.setViewOffset(fullWidth, fullHeight, left + u * 0.6, top + v * 0.6, width, height)
        const previous = renderer.getRenderTarget()
        const auto = renderer.autoClear
        try {
          renderer.setRenderTarget(sample)
          renderer.render(studio, view)
          renderer.setRenderTarget(sum)
          renderer.autoClear = false
          if (i === 0) {
            const color = renderer.getClearColor(new THREE.Color())
            const alpha = renderer.getClearAlpha()
            renderer.setClearColor(0, 0)
            renderer.clear()
            renderer.setClearColor(color, alpha)
          }
          quad.render(renderer)
          if (i === samples - 1) {
            quad.material = finish
            renderer.setRenderTarget(output)
            quad.render(renderer)
          }
        } finally {
          renderer.autoClear = auto
          renderer.setRenderTarget(previous)
        }
        progress(Math.round((part + (i + 1) / samples) * 95 / (rows * columns)))
      }
      await renderer.readRenderTargetPixelsAsync(output, 0, 0, width, height, pixels)
      signal.throwIfAborted()
      const stride = width * 4
      for (let y = 0; y < height; y++) {
        image.data.set(pixels.subarray(y * stride, (y + 1) * stride), (height - 1 - y) * stride)
      }
      context.putImageData(image, left, top)
    }
    return await new Promise<Blob>((resolve, reject) => canvas.toBlob(blob =>
      blob ? resolve(blob) : reject(new Error('PNG export failed.')), 'image/png'))
  } finally {
    sample.dispose()
    sum.dispose()
    output.dispose()
    blend.dispose()
    finish.dispose()
    quad.dispose()
    key.shadow.dispose()
    fill.shadow.dispose()
    wall.geometry.dispose()
    wall.material.dispose()
  }
}
