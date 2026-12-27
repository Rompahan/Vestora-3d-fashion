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
