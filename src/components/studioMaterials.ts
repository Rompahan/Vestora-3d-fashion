import * as THREE from 'three'

// Render-only mannequin finish. The body and garment stay in metre coordinates.
export function mannequin(tone: string, height: number) {
  const material = new THREE.MeshStandardMaterial({ color: tone, roughness: 0.54 })
  material.onBeforeCompile = shader => {
    shader.uniforms.bodyHeight = { value: height }
    shader.vertexShader = 'attribute vec3 restPosition; varying vec3 studioPosition;\n' + shader.vertexShader.replace(
      '#include <begin_vertex>',
      '#include <begin_vertex>\nstudioPosition = (modelMatrix * vec4(restPosition.y > 0. ? restPosition : transformed, 1.0)).xyz;'
    )
    // A fitted base layer on the hips, without another shell that could clip
    // through the hem. Restrict the mask laterally so it never colours hands.
    shader.fragmentShader = 'varying vec3 studioPosition;\nuniform float bodyHeight;\n' +
      shader.fragmentShader.replace('#include <color_fragment>', `
        #include <color_fragment>
        vec3 p = studioPosition / bodyHeight;
        vec3 pore = fract(floor(p * 1550.) * .1031);
        pore += dot(pore, pore.yzx + 31.32);
        diffuseColor.rgb *= 1. + .065 * (fract((pore.x + pore.y) * pore.z) - .5)
          * (1. - smoothstep(.0006,.002,length(fwidth(p))));
        float edge = max(fwidth(p.y), 0.0003);
        float band = smoothstep(-0.144-edge, -0.144+edge, p.y)
                   * (1.0-smoothstep(0.067-edge, 0.067+edge, p.y))
                   * (1.0-smoothstep(0.185, 0.20, abs(p.x)));
        float trim = smoothstep(0.054-edge, 0.054+edge, p.y);
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.031, 0.036, 0.051) * (1.0 - 0.35*trim), band);
      `).replace('#include <opaque_fragment>', `
        // Approximate warm scatter at grazing angles, preserve the base layer.
        float skinMask = 1. - band;
        float wrap = pow(1. - clamp(dot(normal,normalize(vViewPosition)),0.,1.), 2.);
        outgoingLight += diffuseColor.rgb * vec3(.30,.125,.075) * wrap * skinMask;
        outgoingLight += skinMask * diffuseColor.rgb * vec3(.085,.033,.025)
          * max(0., dot(normal,normalize(vec3(-.35,.42,.65))) + .24);
        #include <opaque_fragment>
      `)
  }
  return material
}

// Tileable tangent-space relief. Mipmaps fade out the yarn at full-body scale.
export function weave(fleece: boolean) {
  const size = 128
  const n = new THREE.Vector3()
  const data = new Uint8Array(size * size * 4)
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const u = Math.PI * x / 8
      const v = Math.PI * y / 8
      const dx = Math.sin(2 * u + (fleece ? 1.4 : 0.6) * Math.cos(v))
      const dy = Math.cos(2 * v) * Math.sin(u)
      n.set(dx, dy, 1.6).normalize()
      const i = (y * size + x) * 4
      data[i] = Math.round(127.5 * (n.x + 1))
      data[i + 1] = Math.round(127.5 * (n.y + 1))
      data[i + 2] = Math.round(127.5 * (n.z + 1))
      data[i + 3] = 255
    }
  }
  const texture = new THREE.DataTexture(data, size, size)
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping
  texture.repeat.setScalar(fleece ? 23 : 35)
  texture.generateMipmaps = true
  texture.minFilter = THREE.LinearMipmapLinearFilter
  texture.magFilter = THREE.LinearFilter
  texture.needsUpdate = true
  return texture
}

export function fabric(source: THREE.Material, kind: string, relief: THREE.Texture | null) {
  if (!(source instanceof THREE.MeshStandardMaterial)) return source.clone()
  const material = new THREE.MeshPhysicalMaterial()
  // Preserve the GLB colour, print, alpha, sidedness and authored PBR maps.
  THREE.MeshStandardMaterial.prototype.copy.call(material, source)
  material.defines = { STANDARD: '', PHYSICAL: '' }
  const fleece = kind === 'hoodie'
  material.sheen = fleece ? 0.25 : kind === 'jacket' ? 0.22 : 0.12
  material.sheenColor.copy(source.color).lerp(new THREE.Color(1, 1, 1), 0.2)
  material.sheenRoughness = fleece ? .94 : kind === 'jacket' ? .73 : .83
  material.specularIntensity = fleece ? .26 : kind === 'jacket' ? .54 : .38
  if (!source.roughnessMap) material.roughness = fleece ? 0.94 : 0.81
  if (!source.normalMap && relief) {
    material.normalMap = relief
    material.normalScale.setScalar(fleece ? 0.36 : 0.24)
  }
  // Follow the panel boundaries and UV splits authored into the fitted mesh.
  material.onBeforeCompile = shader => {
    shader.uniforms.suede = { value: kind === 'jacket' ? 1 : 0 }
    shader.uniforms.nap = { value: fleece ? 0.24 : kind === 'shirt' ? 0.13 : 0.18 }
    shader.uniforms.stitchPitch = { value: fleece ? 0.006 : 0.004 }
    shader.vertexShader = 'attribute float _trim; attribute float cuff; varying float wristBand; varying float binding; varying vec3 panel;\n' +
      shader.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\n wristBand = cuff; binding = _trim; panel = position;')
    shader.fragmentShader = 'varying float wristBand; varying float binding; varying vec3 panel; uniform float suede; uniform float stitchPitch; uniform float nap;\n' +
      shader.fragmentShader.replace('#include <color_fragment>', `
        #include <color_fragment>
        // Subtle dye variation stays attached to the material at every angle.
        // Suppress subpixel grain in wide views to avoid shimmering.
        vec3 fiber = panel * 720.;
        float coverage = 1. - smoothstep(.5, 2.2, length(fwidth(fiber)));
        vec3 cell = fract(floor(fiber) * vec3(.1031,.1030,.0973));
        cell += dot(cell, cell.yzx + 33.33);
        float fleck = fract((cell.x + cell.y) * cell.z);
        diffuseColor.rgb *= 1. + nap * coverage * (fleck - .5);
        // Brushed nap and warp direction at millimetre scale.
        float yarn = (panel.y + .001 * sin(panel.x * 660.)) * 3300.;
        float visibility = 1. - smoothstep(.7, 3., fwidth(yarn));
        diffuseColor.rgb *= 1. + .075 * visibility * sin(yarn) * (1. - suede);
        float edge = smoothstep(.55, .95, binding);
        float piping = smoothstep(.42, .64, binding) * (1. - smoothstep(.64, .85, binding));
        // Fade fine stitching below pixel resolution.
        float phase = dot(panel, vec3(1., .92, .77)) / stitchPitch;
        float thread = smoothstep(.2, .6, cos(phase * 6.2831853));
        float detail = 1. - smoothstep(.18, .50, fwidth(phase));
        diffuseColor.rgb *= 1. - .26 * edge + (.16 + .55 * thread * detail) * piping;
        // Raised channels around the knitted wrist, faded below pixel size.
        float ridge = atan(panel.z, abs(panel.x)) * 470.;
        float rib = cos(ridge) * (1. - smoothstep(.8, 3., fwidth(ridge)));
        diffuseColor.rgb *= 1. + wristBand * (.11 * rib - .055);
        float catchLight = cos(phase * 3.14159);
        diffuseColor.rgb *= 1. + edge * detail * .12 * catchLight;
      `).replace('#include <opaque_fragment>', `
        float grazing = pow(1. - clamp(dot(normal,normalize(vViewPosition)),0.,1.), 3.);
        outgoingLight += diffuseColor.rgb * suede * grazing * .29;
        #include <opaque_fragment>
      `)
  }
  return material
}

// Millimetres of geometric clearance, not a pressure or sizing prediction.
export function gapBands(kind: string) {
  return kind === 'shirt' ? [6, 15, 35] : kind === 'hoodie' ? [8, 22, 48] : [10, 25, 55]
}

export function clearanceMaterial(kind: string) {
  return new THREE.ShaderMaterial({
    side: THREE.DoubleSide,
    uniforms: { bands: { value: new THREE.Vector3(...gapBands(kind)) } },
    vertexShader: `
      attribute float _gap_mm;
      varying float gap;
      varying vec3 n;
      void main() {
        gap = _gap_mm;
        n = normalMatrix * normal;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.);
      }`,
    fragmentShader: `
      uniform vec3 bands;
      varying float gap;
      varying vec3 n;
      void main() {
        vec3 tint = gap < bands.x ? vec3(.95,.035,.04)
          : gap < bands.y ? vec3(1.,.35,.015)
          : gap < bands.z ? vec3(.01,.58,.23) : vec3(.026,.23,.95);
        gl_FragColor = vec4(tint * (.58 + .42 * abs(normalize(n).z)), 1.);
        #include <colorspace_fragment>
      }`,
  })
}
