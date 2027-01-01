import test from 'node:test'
import assert from 'node:assert/strict'
import * as THREE from 'three'
import { clearanceMaterial, gapBands, fabric, mannequin, weave } from '../src/components/studioMaterials.ts'

test('cotton and fleece have distinct relief without modifying cached GLBs', () => {
  const base = new THREE.MeshStandardMaterial({ color: '#2563C9', side: THREE.DoubleSide })
  const shirt = fabric(base, 'shirt', weave(false))
  const hoodie = fabric(base, 'hoodie', weave(true))
  assert.equal(base.normalMap, null)
  assert.equal(shirt.side, THREE.DoubleSide)
  assert.ok(shirt.color.equals(base.color))
  assert.ok(hoodie.sheen > shirt.sheen)
  assert.ok(hoodie.roughness > shirt.roughness)
  assert.notDeepEqual(hoodie.normalMap.image.data, shirt.normalMap.image.data)
  assert.equal(shirt.normalMap.generateMipmaps, true)
  assert.equal(hoodie.normalMap.wrapS, THREE.RepeatWrapping)
})

test('jacket retains print, normal and packed roughness / metalness maps', () => {
  const packed = new THREE.Texture()
  const base = new THREE.MeshStandardMaterial({
    map: new THREE.Texture(), normalMap: new THREE.Texture(),
    metalnessMap: packed, roughnessMap: packed, roughness: 0.71,
  })
  const jacket = fabric(base, 'jacket', null)
  for (const key of ['normalMap', 'roughnessMap', 'metalnessMap', 'roughness', 'map']) {
    assert.equal(jacket[key], base[key])
  }
  jacket.map = new THREE.Texture()
  assert.notEqual(jacket.map, base.map)
})

test('each mannequin supplies its own height to the base layer shader', () => {
  for (const height of [1.65, 1.9]) {
    const shader = { ...THREE.ShaderLib.standard, uniforms: {} }
    mannequin('#bb805f', height).onBeforeCompile(shader)
    assert.equal(shader.uniforms.bodyHeight.value, height)
    assert.match(shader.vertexShader, /studioPosition =/)
    assert.match(shader.fragmentShader, /studioPosition \/ bodyHeight/)
  }
})

test('clearance thresholds follow garment type and use millimetres', () => {
  for (const kind of ['shirt', 'hoodie', 'jacket']) {
    const bands = gapBands(kind)
    const material = clearanceMaterial(kind)
    assert.ok(0 < bands[0] && bands[0] < bands[1] && bands[1] < bands[2])
    assert.deepEqual(material.uniforms.bands.value.toArray(), bands)
    assert.match(material.vertexShader, /_gap_mm/)
    material.dispose()
  }
  assert.ok(gapBands('shirt')[2] < gapBands('hoodie')[2])
  assert.ok(gapBands('hoodie')[2] < gapBands('jacket')[2])
})

test('studio attachments match the bundled avatar and include all texture files', async () => {
  const { readFile } = await import('node:fs/promises')
  const asset = name => readFile(new URL('../public/' + name, import.meta.url))
  const glb = await asset('avatar.glb')
  const doc = JSON.parse(glb.toString('utf8', 20, 20 + glb.readUInt32LE(12)))
  const count = doc.accessors[doc.meshes[0].primitives[0].attributes.POSITION].count
  assert.equal(count, 14517)
  const data = JSON.parse(await asset('studio/details.json'))
  for (const name of ['eyes', 'brows', 'lashes', 'hair', 'shoes', 'skin']) {
    const bytes = await asset('studio/' + name + '.webp')
    assert.equal(bytes.toString('ascii', 8, 12), 'WEBP')
    if (name === 'skin') continue
    const { anchor, offset, uv, index } = data[name]
    assert.equal(anchor.length, offset.length)
    assert.equal(anchor.length * 2, uv.length * 3)
    assert.ok(anchor.every(i => Number.isInteger(i) && i >= 0 && i < count))
    assert.ok(offset.every(v => Number.isFinite(v) && Math.abs(v) < 5000))
    assert.ok(index.length > 0 && index.length % 3 === 0)
    assert.ok(index.every(i => Number.isInteger(i) && i >= 0 && i < uv.length / 2))
  }
})

import { armRig, refineHead, relax, fastener } from '../src/components/relaxedPose.ts'

test('relaxed pose preserves rest data, shoe positions and hand width', () => {
  const mesh = new THREE.Mesh()
  assert.equal(armRig(mesh), null)
  const joints = {}
  for (const [side, sign] of [['r', -1], ['l', 1]]) {
    joints['joint-' + side + '-shoulder'] = [.2 * sign, 0, 1.4]
    joints['joint-' + side + '-elbow'] = [.4 * sign, 0, 1.18]
  }
  mesh.userData.vestora_fitting_landmarks = JSON.stringify({ joints })
  const rig = armRig(mesh)
  const rest = new THREE.Float32BufferAttribute([.57,1,.25, .61,1,.25, .24,.1,.1], 3)
  mesh.geometry.setAttribute('position', rest)
  const posed = relax(mesh.geometry, rig)
  const v = i => new THREE.Vector3().fromBufferAttribute(posed.attributes.position, i)
  assert.ok(v(0).x < .45 && v(0).y < .9)
  assert.ok(Math.abs(v(0).distanceTo(v(1)) - .04) < 1e-6)
  assert.equal(v(2).x, rest.getX(2))
  assert.equal(rest.getY(0), 1)
})

test('face refinement retains attachment vertices and normalized UVs', () => {
  const input = new THREE.PlaneGeometry(.1,.1).translate(0,1.65,0)
  const face = refineHead(input,1.75)
  assert.equal(face.index.count, input.index.count * 4)
  assert.deepEqual(face.attributes.position.array.slice(0,12), input.attributes.position.array)
  assert.ok(face.attributes.uv.array.every(x => x >= 0 && x <= 1))
})

test('zipper instances stay at the two front edges', () => {
  const g = new THREE.PlaneGeometry(.04,.6,1,100).translate(0,1.2,.15)
  const zip = fastener(g)
  assert.ok(zip.count > 100)
  for (let i = 0; i < zip.count; i++) {
    const m = new THREE.Matrix4()
    zip.getMatrixAt(i,m)
    assert.ok(Math.abs(Math.abs(m.elements[12]) - .019) < 1e-5)
    assert.ok(m.elements[14] > .15)
  }
})

test('scan registration is finite, bounded and unique per vertex', async () => {
  const { readFile } = await import('node:fs/promises')
  const { portrait } = JSON.parse(await readFile(new URL('../public/studio/details.json', import.meta.url), 'utf8'))
  const seen = new Set()
  assert.equal(portrait.length % 4, 0)
  for (let i=0; i<portrait.length; i+=4) {
    const index = portrait[i]
    assert.ok(Number.isInteger(index) && index >= 0 && index < 14517 && !seen.has(index))
    seen.add(index)
    assert.ok(Math.hypot(...portrait.slice(i+1,i+4)) < 1000)
  }
  assert.ok(seen.size > 1500)
})

test('sparse front opening stays continuous beside pocket vertices', () => {
  const geometry = new THREE.BufferGeometry()
  const points = []
  for (const sign of [-1, 1]) {
    for (const [a,b] of [[.02,.08],[.055,.07]]) {
      points.push(sign*a,.9,.16, sign*a,1.5,.16, sign*b,1.5,.16)
    }
  }
  geometry.setAttribute('position',new THREE.Float32BufferAttribute(points,3))
  const zip = fastener(geometry)
  assert.ok(zip.count > 140)
  const matrix = new THREE.Matrix4()
  for (let i=0; i<zip.count; i++) {
    zip.getMatrixAt(i,matrix)
    assert.ok(Math.abs(Math.abs(matrix.elements[12])-.019)<1e-5)
  }
})
