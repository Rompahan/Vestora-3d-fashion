import React, { useEffect, useLayoutEffect } from 'react'
import { useGLTF } from '@react-three/drei'
import * as THREE from 'three'

export default function StandardAvatarModel({
  modelPath,
  position,
  scale,
  rotation,
  customTexture,
  normalize = true
}: any) {
  const gltf = useGLTF(modelPath) as any
  const clonedScene = React.useMemo(() => (gltf.scene ? gltf.scene.clone() : null), [gltf])

  // Task 1: Bounding box normalization & centering (Giant models fix)
  useLayoutEffect(() => {
    if (!clonedScene) return

    // Reset transforms before measuring
    clonedScene.scale.set(1, 1, 1)
    clonedScene.position.set(0, 0, 0)

    if (!normalize) {
      return
    }

    const box = new THREE.Box3().setFromObject(clonedScene)
    const size = new THREE.Vector3()
    box.getSize(size)
    const center = new THREE.Vector3()
    box.getCenter(center)

    if (size.y > 0) {
      const targetHeight = 1.6 // Human height units (~1.5 - 1.8)
      const scaleFactor = targetHeight / size.y

      clonedScene.scale.set(scaleFactor, scaleFactor, scaleFactor)
      clonedScene.position.set(
        -center.x * scaleFactor,
        -center.y * scaleFactor,
        -center.z * scaleFactor
      )
    }
  }, [clonedScene, normalize])

  // Task 2: AI Photo to 3D texture loading & mapping
  useEffect(() => {
    if (!clonedScene || !customTexture) return

    const loader = new THREE.TextureLoader()
    loader.load(customTexture, (texture) => {
      texture.colorSpace = THREE.SRGBColorSpace
      texture.needsUpdate = true

      clonedScene.traverse((child: any) => {
        if (child.isMesh) {
          if (Array.isArray(child.material)) {
            child.material.forEach((mat: any) => {
              mat.map = texture
              mat.needsUpdate = true
            })
          } else if (child.material) {
            child.material.map = texture
            child.material.needsUpdate = true
          }
        }
      })
    })
  }, [clonedScene, customTexture])

  if (!clonedScene) return null
  return (
    <group position={position} scale={scale} rotation={rotation}>
      <primitive object={clonedScene} />
    </group>
  )
}
