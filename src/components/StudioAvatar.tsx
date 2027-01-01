import { refineHead } from './relaxedPose'
import { Component, useEffect, useMemo, type ReactNode } from 'react'
import { useLoader } from '@react-three/fiber'
import * as THREE from 'three'
import { mannequin } from './studioMaterials'

type Attachment = { anchor: number[], offset: number[], uv: number[], index: number[] }

// MPFB's evaluated mesh has the same vertex order across body measurements.
// Follow three nearby skin vertices per accessory vertex without modifying the fit.
function attach(body: THREE.BufferAttribute | THREE.InterleavedBufferAttribute, part: Attachment, scale: number) {
  const positions = new Float32Array(part.offset.length)
  const point = new THREE.Vector3()
  const sample = new THREE.Vector3()
  for (let i = 0; i < positions.length; i += 3) {
    point.fromArray(part.offset, i).multiplyScalar(scale / 100000)
    for (let j = 0; j < 3; j++) {
      point.addScaledVector(sample.fromBufferAttribute(body, part.anchor[i + j]), 1 / 3)
    }
    point.toArray(positions, i)
  }
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3))
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(part.uv.map(v => v / 65535), 2))
  geometry.setIndex(part.index)
  geometry.computeVertexNormals()
  return geometry
}

type AvatarProps = { source: THREE.Group, tone: string, height: number }

class DetailBoundary extends Component<{ children: ReactNode, fallback: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() { return this.state.failed ? this.props.fallback : this.props.children }
}

function PlainAvatar({ source, tone, height }: AvatarProps) {
  const skin = useMemo(() => mannequin(tone, height), [tone, height])
  useEffect(() => () => skin.dispose(), [skin])
  const model = useMemo(() => {
    const body = source.clone(true)
    body.traverse(node => {
      if (node instanceof THREE.Mesh) {
        node.material = skin
        node.castShadow = node.receiveShadow = true
      }
    })
    return body
  }, [source, skin])
  return <primitive object={model} />
}

export default function StudioAvatar(props: AvatarProps) {
  return <DetailBoundary fallback={<PlainAvatar {...props} />}>
    <TexturedAvatar {...props} />
  </DetailBoundary>
}

const accessories = ['eyes', 'hair', 'shoes', 'brows', 'lashes']
const urls = ['skin', ...accessories, 'hair-normal'].map(name => '/studio/' + name + '.webp')

function TexturedAvatar({ source, tone, height }: AvatarProps) {
  const file = useLoader(THREE.FileLoader, '/studio/details.json')
  const details = useMemo(() => JSON.parse(String(file)) as Record<string, Attachment> & { portrait: number[] }, [file])
  const textures = useLoader(THREE.TextureLoader, urls)
  const maps = useMemo(() => textures.map((source, i) => {
    const map = source.clone()
    map.colorSpace = i === urls.length - 1 ? THREE.NoColorSpace : THREE.SRGBColorSpace
    map.anisotropy = 4
    // Body UVs are glTF, accessory UVs follow the original OBJ convention.
    map.flipY = i !== 0
    return map
  }), [textures])
  useEffect(() => () => maps.forEach(map => map.dispose()), [maps])
  const model = useMemo(() => {
    const body = source.clone(true)
    const mesh = body.getObjectByProperty('isMesh', true) as THREE.Mesh
    let position = mesh.geometry.getAttribute('position')
    const skin = mannequin(tone, height)
    const owned: THREE.Material[] = [skin]
    const extra: THREE.BufferGeometry[] = []
    mesh.castShadow = mesh.receiveShadow = true
    mesh.material = skin
    if (position.count === 14517 && mesh.geometry.hasAttribute('uv')) {
      // New identity is bound to MPFB indices, including vertices split at UV seams.
      const portrait = mesh.geometry.clone()
      position = portrait.getAttribute('position')
      const scale = height / 1.74977 / 100000
      const delta = details.portrait
      for (let i = 0; i < delta.length; i += 4) {
        const k = delta[i]
        position.setXYZ(k, position.getX(k) + delta[i + 1] * scale,
          position.getY(k) + delta[i + 2] * scale, position.getZ(k) + delta[i + 3] * scale)
      }
      portrait.computeVertexNormals()
      const head = window.matchMedia('(max-width: 600px)').matches
        ? portrait : refineHead(portrait, height)
      if (head === portrait && !head.hasAttribute('restPosition')) {
        head.setAttribute('restPosition', position.clone())
      }
      if (head !== portrait) portrait.dispose()
      if (head !== mesh.geometry) extra.push(head)
      mesh.geometry = head
      skin.map = maps[0]
      skin.color.set(tone === '#e6b89a' ? '#ffffff' : tone === '#bb805f' ? '#f7d8c0' : '#99644c')
      for (const [i, name] of accessories.entries()) {
        const geometry = attach(position, details[name], height / 1.74977)
        const material = new THREE.MeshStandardMaterial({
          map: maps[i + 1], roughness: [0.14, 0.76, 0.8, 0.84, 0.8][i],
          side: THREE.DoubleSide, alphaTest: name === 'hair' ? 0.28 : 0.05,
          transparent: name === 'brows' || name === 'lashes',
          depthWrite: name !== 'brows' && name !== 'lashes',
        })
        if (name === 'hair') {
          material.normalMap = maps[maps.length - 1]
          material.normalScale.set(.83, .83)
          material.alphaToCoverage = true
          material.onBeforeCompile = shader => {
            shader.fragmentShader = shader.fragmentShader.replace('#include <color_fragment>', `
              #include <color_fragment>
              float strand = vMapUv.x * 1600. + 3. * sin(vMapUv.y * 27.);
              diffuseColor.rgb *= 1. + .19 * sin(strand) * (1. - smoothstep(.5,3.,fwidth(strand)));
            `)
          }
        }
        if (name === 'eyes') {
          // A rectangular catchlight from the studio softbox on the cornea.
          material.onBeforeCompile = shader => {
            shader.fragmentShader = shader.fragmentShader.replace('#include <opaque_fragment>', `
              vec3 reflection = reflect(-normalize(vViewPosition), normal);
              vec2 delta = abs(reflection.xy - vec2(-0.36, 0.48));
              float spot = (1.0 - smoothstep(.08,.15,delta.x)) * (1.0 - smoothstep(.11,.16,delta.y));
              outgoingLight += vec3((spot * .63 + .22 * (1. - smoothstep(.04,.10,length(reflection.xy - vec2(.41,.2))))) * smoothstep(.1,.6,reflection.z) * .94);
              #include <opaque_fragment>
            `)
          }
        }
        const detail = new THREE.Mesh(geometry, material)
        detail.castShadow = detail.receiveShadow = true
        detail.name = name
        mesh.add(detail)
        owned.push(material)
        extra.push(geometry)
      }
    }
    return { body, owned, extra }
  }, [source, maps, height, tone, details])
  useEffect(() => () => {
    for (const resource of [...model.owned, ...model.extra]) resource.dispose()
  }, [model])
  return <primitive object={model.body} />
}
