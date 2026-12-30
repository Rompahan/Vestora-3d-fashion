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
