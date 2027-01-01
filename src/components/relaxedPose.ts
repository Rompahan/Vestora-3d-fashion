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

function hipShift(y: number, rig: Rig | null) {
  if (!rig) return 0
  const shoulder = rig[1].shoulder[2]
  return shoulder * .022 * smooth(y / shoulder, .13, .46) * (1 - .78 * smooth(y / shoulder, .75, 1.04))
}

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
    const bend = (sign > 0 ? .13 : .15) * smooth((Math.abs(x) - Math.abs(e[0])) / span, -.16, .31)
    const depth = z + e[1]
    const wrist = Math.hypot(dx - Math.abs(e[0] - s[0]), y - e[2], depth)
    cuffs[i] = smooth(wrist / span, .78, .88) * smooth(dx / span, .84, 1.03)
    const h = (y - e[2]) * Math.cos(bend) - depth * Math.sin(bend) + e[2]
    // Limit the rotation inside the armpit to avoid folding the panel
    // back over itself where the sleeve meets the side seam.
    const rotation = Math.max(0, Math.atan2(Math.abs(e[0] - s[0]), s[2] - e[2]) - (sign > 0 ? .265 : .315))
    const inner = Math.max(0, Math.atan2(dx, s[2] - h))
    const limit = rotation * .70 * weight
    const ease = Math.tanh(inner * .64 / Math.max(limit, .001))
    const angle = limit * THREE.MathUtils.lerp(ease, 1, smooth(dx/span,.87,1.16))
      * (1 - smooth((y - s[2]) / span, -.04, .14))
    const curl = smooth(wrist / span, 1.42, 1.62) * smooth(dx / span, .97, 1.19)
    const c = Math.cos(angle), a = Math.sin(angle)
    p.setXYZ(i, s[0] + sign * (dx * c + (h - s[2]) * a - curl * span * .087),
      s[2] + (h - s[2]) * c - dx * a, depth * Math.cos(bend) + (y - e[2]) * Math.sin(bend) - e[1])
  }
  // Shift the pelvis over the supporting leg, keep both soles stationary.
  // Yaw the head above the collar. All layers use identical world coordinates.
  const shoulder = rig[1].shoulder[2]
  const centre = -rig[1].shoulder[1]
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), y = p.getY(i), z = p.getZ(i)
    const level = y / shoulder
    // Distal hand vertices share a rigid offset, independent of finger spacing.
    const lean = smooth(level, .55, 1) * (1 - cuffs[i])
    const drop = .012 * shoulder * smooth(Math.abs(x) / shoulder, .055, .16) * lean
    const yaw = -.105 * smooth(level, 1.095, 1.16)
    p.setXYZ(i, x * Math.cos(yaw) + (z-centre) * Math.sin(yaw) + hipShift(y, rig),
      y - drop + .018 * x * lean, centre + .009 * shoulder * Math.sin(lean * Math.PI) + (z-centre) * Math.cos(yaw) - x * Math.sin(yaw))
  }
  geometry.setAttribute('cuff', new THREE.BufferAttribute(cuffs, 1))
  geometry.computeVertexNormals()
  geometry.computeBoundingSphere()
  geometry.computeBoundingBox()
  return geometry
}

// Sample the two open front edges of the outer jacket, excluding the tee.
// Each tooth follows the fitted panel instead of a straight overlay.
export function fastener(g: THREE.BufferGeometry, rig: Rig | null = null) {
  const p = g.getAttribute('position')
  const box = new THREE.Box3().setFromBufferAttribute(p as THREE.BufferAttribute)
  const bottom = box.min.y + .022
  const rows = Math.floor((box.max.y - bottom) * .79 / .006)
  const pieces = new THREE.InstancedMesh(new THREE.BoxGeometry(.0036, .003, .0025),
    new THREE.MeshStandardMaterial({color: 0x9e8879, metalness: .55, roughness: .42}), rows * 2 + 2)
  let count = 0
  for (const sign of [-1, 1]) {
    const edge: THREE.Vector3[] = []
    // Sample the actual front opening at each tooth height. Picking the nearest
    // vertex in a thin bin can jump to a pocket when a border triangle spans it.
    const index = g.getIndex()
    const at = (i: number) => index ? index.getX(i) : i
    for (let i = 0; i < (index?.count ?? p.count); i++) {
      const a = at(i), b = at(i % 3 === 2 ? i-2 : i+1)
      const ya = p.getY(a), yb = p.getY(b)
      if (ya === yb || p.getX(a) * p.getX(b) < 0 || Math.min(Math.abs(p.getX(a)), Math.abs(p.getX(b))) > .13) continue
      const start = Math.max(0, Math.ceil((Math.min(ya,yb)-bottom)/.006))
      const end = Math.min(rows-1, Math.floor((Math.max(ya,yb)-bottom)/.006))
      for (let row = start; row <= end; row++) {
        const y = bottom + row * .006
        const t = (y-ya)/(yb-ya)
        const x = (THREE.MathUtils.lerp(p.getX(a),p.getX(b),t) - hipShift(y,rig)) * sign
        const z = THREE.MathUtils.lerp(p.getZ(a),p.getZ(b),t)
        if (z < .045 || x < .003 || x > .082) continue
        if (!edge[row] || x < edge[row].x) edge[row] = new THREE.Vector3(x,y,z)
      }
    }
    const first = edge.find(Boolean)
    // Continuous teeth, including bins missing from a sparse edge.
    let last = -1
    edge.forEach((point, row) => {
      if (last >= 0 && row-last <= 5) {
        for (let i = last+1; i < row; i++) {
          edge[i] = edge[last].clone().lerp(point, (i-last)/(row-last))
        }
      }
      last = row
    })
    edge.forEach((point, row) => {
      const next = edge[row + 1] ?? point
      const prev = edge[row - 1] ?? point
      const v = point.clone().multiplyScalar(2).add(prev).add(next).multiplyScalar(.25)
      const x = hipShift(v.y, rig) + sign * (v.x - .001)
      const y = bottom + row * .006
      pieces.setMatrixAt(count++, new THREE.Matrix4().makeTranslation(x, y, v.z + .001))
      if (sign === 1 && point === first) {
        pieces.setMatrixAt(count++, new THREE.Matrix4().makeScale(2.4, 3, 1.8).setPosition(x,y,v.z+.003))
        pieces.setMatrixAt(count++, new THREE.Matrix4().makeScale(1.35, 4, 1).setPosition(x,y-.008,v.z+.006))
      }
    })
  }
  pieces.count = count
  return pieces
}

// Refine head and hands. Midpoints projected onto endpoint tangent planes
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
  const rest = input.getAttribute('restPosition')
  const reference = rest ?? pos
  const restXYZ = Array.from({length: pos.count * 3}, (_, i) => reference.getComponent(Math.floor(i/3), i%3))
  const detail = (i: number) => Math.max(smooth(reference.getY(i) / height, .872, .915),
    smooth(Math.abs(reference.getX(i)) / height, .285, .326))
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
    const factor = .125 * Math.min(detail(a),detail(b)) * smooth(u.dot(v), .45, .9)
    const id = xyz.length / 3
    x.lerp(y,.5).addScaledVector(u,-factor*d.dot(u)).addScaledVector(v,factor*d.dot(v)).toArray(xyz,xyz.length)
    u.add(v).normalize().toArray(n,n.length)
    tex.push((uv.getX(a)+uv.getX(b))/2,(uv.getY(a)+uv.getY(b))/2)
    for (let j=0; j<3; j++) restXYZ.push((restXYZ[a*3+j]+restXYZ[b*3+j])*.5)
    edges.set(key,id)
    return id
  }
  for (let i = 0; i < index.count; i += 3) {
    const a = index.getX(i), b = index.getX(i+1), c = index.getX(i+2)
    if (Math.max(detail(a),detail(b),detail(c)) === 0) faces.push(a,b,c)
    else {
      const ab = split(a,b), bc = split(b,c), ca = split(c,a)
      faces.push(a,ab,ca, ab,b,bc, ca,bc,c, ab,bc,ca)
    }
  }
  const g = new THREE.BufferGeometry()
  g.setAttribute('position',new THREE.Float32BufferAttribute(xyz,3))
  g.setAttribute('normal',new THREE.Float32BufferAttribute(n,3))
  g.setAttribute('uv',new THREE.Float32BufferAttribute(tex,2))
  g.setAttribute('restPosition', new THREE.Float32BufferAttribute(restXYZ, 3))
  g.setIndex(faces)
  return g
}

// Close only marked open edges. Keep the panel and its fit attributes intact.
export function hemWall(panel: THREE.BufferGeometry, thickness: number) {
  const trim = panel.getAttribute('_trim'), index = panel.index
  if (!trim || !index) return null
  const p = panel.getAttribute('position'), n = panel.getAttribute('normal')
  const boundary = new Map<number, [number, number]>()
  for (let i = 0; i < index.count; i += 3) {
    for (let j = 0; j < 3; j++) {
      const a = index.getX(i+j), b = index.getX(i+(j+1)%3)
      if (trim.getX(a) < .8 || trim.getX(b) < .8) continue
      const key = Math.min(a,b) * p.count + Math.max(a,b)
      if (!boundary.delete(key)) boundary.set(key, [a,b])
    }
  }
  if (!boundary.size) return null
  const vertices: number[] = [], triangles: number[] = []
  for (const pair of boundary.values()) {
    const i = vertices.length / 3
    for (const id of pair) {
      const v = new THREE.Vector3().fromBufferAttribute(p,id)
      vertices.push(v.x,v.y,v.z)
      v.addScaledVector(new THREE.Vector3().fromBufferAttribute(n,id), -thickness)
      vertices.push(v.x,v.y,v.z)
    }
    triangles.push(i,i+1,i+2, i+2,i+1,i+3)
  }
  const g = new THREE.BufferGeometry()
  g.setAttribute('position', new THREE.Float32BufferAttribute(vertices,3))
  g.setIndex(triangles)
  g.computeVertexNormals()
  return g
}
