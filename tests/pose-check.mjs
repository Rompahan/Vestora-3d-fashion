// Run after backend/tests/test_garment_fitting.py --simulate-cloth.
import { execFileSync } from 'node:child_process'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { mkdtempSync, writeFileSync, rmSync, readFileSync } from 'node:fs'
import * as THREE from 'three'
import { MeshBVH } from 'three-mesh-bvh'
import { armRig, relax } from '../src/components/relaxedPose.ts'

function meshes(file) {
  const bytes = readFileSync('backend/generated/tests/' + file + '.glb')
  const end = 20 + bytes.readUInt32LE(12)
  const doc = JSON.parse(bytes.toString('utf8',20,end))
  const attribute = id => {
    const a = doc.accessors[id], view = doc.bufferViews[a.bufferView]
    const T = {5123:Uint16Array,5125:Uint32Array,5126:Float32Array}[a.componentType]
    const width = a.type === 'VEC3' ? 3 : 1
    if (view.byteStride && view.byteStride !== width * T.BYTES_PER_ELEMENT) throw Error('Unexpected stride')
    const offset = bytes.byteOffset + end + 8 + (view.byteOffset || 0) + (a.byteOffset || 0)
    return new THREE.BufferAttribute(new T(bytes.buffer,offset,a.count*width),width)
  }
  return doc.nodes.filter(node => node.mesh !== undefined).flatMap(node => {
    if (node.matrix || node.translation || node.rotation || node.scale) throw Error('Expected baked transforms')
    return doc.meshes[node.mesh].primitives.map(p => {
      const g = new THREE.BufferGeometry()
      g.setAttribute('position',attribute(p.attributes.POSITION))
      if (p.attributes._GAP_MM !== undefined) g.setAttribute('gap',attribute(p.attributes._GAP_MM))
      g.setIndex(attribute(p.indices))
      const mesh = new THREE.Mesh(g)
      mesh.userData = node.extras || {}
      return mesh
    })
  })
}
const folder = mkdtempSync(join(tmpdir(), 'vestora-pose-'))
try {
  for (const size of ['small','medium','alternate_proportions','large']) {
    const [body] = meshes(size)
    const rig = armRig(body)
    if (!rig) throw Error('Missing joints')
    const tree = new MeshBVH(relax(body.geometry,rig))
    for (const kind of ['shirt','hoodie','jacket']) {
      let hits = 0
      const parts = []
      const zones = { sleeve: [], neckline: [], hem: [] }
      for (const panel of meshes('garments/'+size+'_'+kind+'_cloth')) {
        // Measure the original drape. A visual pose does not recompute gaps.
        const geo = panel.geometry
        geo.computeBoundingBox()
        const {min,max} = geo.boundingBox
        const {position,gap} = geo.attributes
        for (let i = 0; i < position.count; i++) {
          const x = Math.abs(position.getX(i)), y = position.getY(i)
          const clearance = gap.getX(i)
          if (!Number.isFinite(clearance) || clearance < 0) throw Error('Invalid gap')
          if (x > .91 * Math.max(max.x,-min.x) && max.x > .30) zones.sleeve.push(clearance)
          if (x < .09 && y > max.y-.06) zones.neckline.push(clearance)
          if (x < .17 && y < min.y+.04) zones.hem.push(clearance)
        }
        const posed = relax(panel.geometry,rig)
        parts.push([Array.from(posed.attributes.position.array),Array.from(posed.index.array)])
        tree.bvhcast(new MeshBVH(posed),new THREE.Matrix4(),{
          intersectsTriangles(a,b) { if (a.intersectsTriangle(b)) hits++; return false },
        })
      }
      writeFileSync(join(folder,size+'_'+kind+'.json'),JSON.stringify(parts))
      const medians = {}
      for (const [zone,values] of Object.entries(zones)) {
        if (!values.length) throw Error('Missing samples for '+size+' '+kind+' '+zone)
        values.sort((a,b)=>a-b)
        const mm = values[Math.floor(values.length/2)]
        medians[zone] = Math.round(mm)
        if (mm > (zone === 'sleeve' ? 65 : 130)) throw Error('Excessive gap '+zone+' '+mm)
      }
      console.log(size,kind,hits,medians)
      if (hits) process.exitCode=1
    }
  }
  execFileSync(process.env.BLENDER_EXECUTABLE || 'blender',
    ['--background', '--factory-startup', '--python-exit-code', '1', '--python', 'tests/pose-crossings.py', '--', folder],
    { stdio: 'inherit' })
} finally {
  rmSync(folder, {recursive:true, force:true})
}
