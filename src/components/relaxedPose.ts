import * as THREE from 'three'

type Joint = [number, number, number]
type Arm = { shoulder: Joint, elbow: Joint }
export type Rig = Arm[]

// Blender stores joint landmarks in Z-up metres. GLTF uses Y up.
export function armRig(body: THREE.Group): Rig | null {
  const raw = body.getObjectByProperty('isMesh', true)?.userData.vestora_fitting_landmarks
  if (!raw) return null
  try {
    const { joints } = JSON.parse(raw)
    const rig = ['r', 'l'].map(side => ({
      shoulder: joints['joint-' + side + '-shoulder'],
      elbow: joints['joint-' + side + '-elbow'],
    }))
    return rig.every(a => [a.shoulder, a.elbow].every(j =>
      Array.isArray(j) && j.length === 3 && j.every(Number.isFinite))) ? rig : null
  } catch { return null }
}

const smooth = THREE.MathUtils.smoothstep

// Apply the same continuous field to skin and sleeves. No changes to the
// source GLB, landmarks, fit measurements or inspection view.
export function relax(source: THREE.BufferGeometry, rig: Rig) {
  const geometry = source.clone()
  const p = geometry.getAttribute('position')
  const cuffs = new Float32Array(p.count)
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), y = p.getY(i), z = p.getZ(i)
    const sign = x < 0 ? -1 : 1
    const { shoulder: s, elbow: e } = rig[x < 0 ? 0 : 1]
    const span = Math.hypot(e[0] - s[0], e[2] - s[2])
    if (span < 0.1) continue
    const dx = Math.abs(x) - Math.abs(s[0])
    // Never influence legs, hips or footwear, even on broad bodies.
    const weight = smooth(y / s[2], .48, .61) * smooth(dx / span, -.12, .23)
    if (!weight) continue
    const bend = .40 * smooth((Math.abs(x) - Math.abs(e[0])) / span, -.16, .31)
    const depth = z + e[1]
    const wrist = Math.hypot(dx - Math.abs(e[0] - s[0]), y - e[2], depth)
    cuffs[i] = smooth(wrist / span, .78, .88) * smooth(dx / span, .84, 1.03)
    const h = (y - e[2]) * Math.cos(bend) - depth * Math.sin(bend) + e[2]
    // Limit the rotation inside the armpit to avoid folding the panel
    // back over itself where the sleeve meets the side seam.
    const rotation = Math.max(0, Math.atan2(Math.abs(e[0] - s[0]), s[2] - e[2]) - .29)
    const inner = Math.atan2(Math.max(0, dx), Math.max(0, s[2] - h))
    const angle = THREE.MathUtils.lerp(Math.min(weight * rotation, inner * .62),
      weight * rotation, smooth(dx / span, .23, .52))
    const c = Math.cos(angle), a = Math.sin(angle)
    p.setXYZ(i, s[0] + sign * (dx * c + (h - s[2]) * a),
      s[2] + (h - s[2]) * c - dx * a, depth * Math.cos(bend) + (y - e[2]) * Math.sin(bend) - e[1])
  }
  geometry.setAttribute('cuff', new THREE.BufferAttribute(cuffs, 1))
  geometry.computeVertexNormals()
  geometry.computeBoundingSphere()
  geometry.computeBoundingBox()
  return geometry
}

// Sample the two open front edges of the outer jacket, excluding the tee.
// Each tooth follows the fitted panel instead of a straight overlay.
export function fastener(g: THREE.BufferGeometry) {
  const p = g.getAttribute('position')
  const box = new THREE.Box3().setFromBufferAttribute(p as THREE.BufferAttribute)
  const bottom = box.min.y + .022
  const rows = Math.floor((box.max.y - bottom) * .79 / .006)
  const pieces = new THREE.InstancedMesh(new THREE.BoxGeometry(.0045, .0035, .003),
    new THREE.MeshStandardMaterial({color: 0x9e8879, metalness: .55, roughness: .42}), rows * 2)
  let count = 0
  for (const sign of [-1, 1]) {
    const edge: THREE.Vector3[] = []
    for (let i = 0; i < p.count; i++) {
      const x = p.getX(i) * sign, y = p.getY(i), z = p.getZ(i)
      const row = Math.round((y - bottom) / .006)
      if (row < 0 || row >= rows || z < .045 || x < .003 || x > .082) continue
      if (!edge[row] || x < edge[row].x) edge[row] = new THREE.Vector3(x, y, z)
    }
    edge.forEach((point, row) => {
      const next = edge[row + 1] ?? point
      const prev = edge[row - 1] ?? point
      const v = point.clone().multiplyScalar(2).add(prev).add(next).multiplyScalar(.25)
      pieces.setMatrixAt(count++, new THREE.Matrix4().makeTranslation(sign * (v.x - .001), bottom + row * .006, v.z + .001))
    })
  }
  pieces.count = count
  return pieces
}

// Refine just the head. Midpoints projected onto endpoint tangent planes
// soften the silhouette while the original vertices anchor eyes and hair.
export function refineHead(input: THREE.BufferGeometry, height: number) {
  const pos = input.getAttribute('position'), normals = input.getAttribute('normal')
  const uv = input.getAttribute('uv'), index = input.index
  if (!index || !uv || !normals) return input
  const xyz: number[] = [], n: number[] = [], tex: number[] = [], faces: number[] = []
  for (let i = 0; i < pos.count; i++) {
    xyz.push(pos.getX(i), pos.getY(i), pos.getZ(i))
    n.push(normals.getX(i), normals.getY(i), normals.getZ(i))
    tex.push(uv.getX(i), uv.getY(i))
  }
  const edges = new Map<number, number>()
  const split = (a: number, b: number) => {
    const key = Math.min(a,b) * pos.count + Math.max(a,b)
    const known = edges.get(key)
    if (known !== undefined) return known
    const x = new THREE.Vector3().fromBufferAttribute(pos, a)
    const y = new THREE.Vector3().fromBufferAttribute(pos, b)
    const u = new THREE.Vector3().fromBufferAttribute(normals, a)
    const v = new THREE.Vector3().fromBufferAttribute(normals, b)
    const d = y.clone().sub(x)
    const factor = .125 * smooth(Math.min(x.y,y.y) / height, .872, .915) * smooth(u.dot(v), .45, .9)
    const id = xyz.length / 3
    x.lerp(y,.5).addScaledVector(u,-factor*d.dot(u)).addScaledVector(v,factor*d.dot(v)).toArray(xyz,xyz.length)
    u.add(v).normalize().toArray(n,n.length)
    tex.push((uv.getX(a)+uv.getX(b))/2,(uv.getY(a)+uv.getY(b))/2)
    edges.set(key,id)
    return id
  }
  for (let i = 0; i < index.count; i += 3) {
    const a = index.getX(i), b = index.getX(i+1), c = index.getX(i+2)
    if (Math.max(pos.getY(a),pos.getY(b),pos.getY(c)) < height * .87) faces.push(a,b,c)
    else {
      const ab = split(a,b), bc = split(b,c), ca = split(c,a)
      faces.push(a,ab,ca, ab,b,bc, ca,bc,c, ab,bc,ca)
    }
  }
  const g = new THREE.BufferGeometry()
  g.setAttribute('position',new THREE.Float32BufferAttribute(xyz,3))
  g.setAttribute('normal',new THREE.Float32BufferAttribute(n,3))
  g.setAttribute('uv',new THREE.Float32BufferAttribute(tex,2))
  const rest = input.getAttribute('restPosition')
  if (rest) {
    const original = new THREE.Float32BufferAttribute(xyz, 3)
    for (let i = 0; i < rest.count; i++) original.setXYZ(i, rest.getX(i), rest.getY(i), rest.getZ(i))
    g.setAttribute('restPosition', original)
  }
  g.setIndex(faces)
  return g
}
