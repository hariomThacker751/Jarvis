'use client'

import { Canvas, useFrame } from '@react-three/fiber'
import { useRef, useMemo } from 'react'
import * as THREE from 'three'

interface JarvisCore3DProps {
  state: string
  audioData?: Uint8Array | null
}

function ParticleSphere({ count = 4000, state }: { count: number; state: string }) {
  const mesh = useRef<THREE.Points>(null)
  const time = useRef(0)

  const colorIdle = useMemo(() => new THREE.Color('#10b981'), [])
  const colorActive = useMemo(() => new THREE.Color('#34d399'), [])
  const colorThinking = useMemo(() => new THREE.Color('#06b6d4'), [])
  const colorListening = useMemo(() => new THREE.Color('#fbbf24'), [])
  const colorSpeaking = useMemo(() => new THREE.Color('#34d399'), [])
  const colorTarget = useMemo(() => new THREE.Color(), [])

  const { positions, originalPositions, spreadFactors } = useMemo(() => {
    const pos = new Float32Array(count * 3)
    const orig = new Float32Array(count * 3)
    const spread = new Float32Array(count)

    for (let i = 0; i < count; i++) {
      const theta = Math.random() * Math.PI * 2
      const phi = Math.acos(2 * Math.random() - 1)
      const r = 1.5 + Math.random() * 1.2

      const x = r * Math.sin(phi) * Math.cos(theta)
      const y = r * Math.sin(phi) * Math.sin(theta)
      const z = r * Math.cos(phi)

      pos[i * 3] = x
      pos[i * 3 + 1] = y
      pos[i * 3 + 2] = z

      orig[i * 3] = x
      orig[i * 3 + 1] = y
      orig[i * 3 + 2] = z

      spread[i] = Math.random()
    }
    return { positions: pos, originalPositions: orig, spreadFactors: spread }
  }, [count])

  useFrame((_, delta) => {
    if (!mesh.current) return
    time.current += delta
    const t = time.current

    mesh.current.rotation.y += delta * 0.08
    mesh.current.rotation.x += delta * 0.02

    const speed = state === 'listening' || state === 'speaking' ? 1.5 : state === 'thinking' || state === 'executing' ? 1.2 : 0.6
    mesh.current.rotation.y += delta * 0.08 * speed
    mesh.current.rotation.x += delta * 0.02 * speed

    if (state === 'listening') {
      colorTarget.lerpColors(colorListening, colorActive, Math.sin(t * 2) * 0.5 + 0.5)
    } else if (state === 'speaking') {
      colorTarget.lerpColors(colorSpeaking, new THREE.Color('#ffffff'), Math.sin(t * 3) * 0.3 + 0.5)
    } else if (state === 'thinking' || state === 'executing') {
      colorTarget.lerpColors(colorThinking, colorActive, Math.sin(t * 1.5) * 0.5 + 0.5)
    } else {
      colorTarget.lerpColors(colorIdle, new THREE.Color('#065f46'), 0.3)
    }
    ;(mesh.current.material as THREE.PointsMaterial).color.copy(colorTarget)

    const currentPos = mesh.current.geometry.attributes.position.array as Float32Array
    const breathing = 1 + Math.sin(t * 1.5) * 0.03
    const pulse = state !== 'idle' ? 1 + Math.sin(t * 3) * 0.05 : 1

    for (let i = 0; i < count; i++) {
      const ix = i * 3
      const iy = i * 3 + 1
      const iz = i * 3 + 2

      const expansion = breathing * pulse * (1 + spreadFactors[i] * 0.15)
      currentPos[ix] = originalPositions[ix] * expansion
      currentPos[iy] = originalPositions[iy] * expansion
      currentPos[iz] = originalPositions[iz] * expansion
    }

    mesh.current.geometry.attributes.position.needsUpdate = true

    const size = state !== 'idle' ? 0.025 + Math.sin(t * 2) * 0.008 : 0.018
    ;(mesh.current.material as THREE.PointsMaterial).size = size
  })

  return (
    <points ref={mesh}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
      </bufferGeometry>
      <pointsMaterial
        color="#10b981"
        size={0.018}
        transparent
        opacity={0.9}
        sizeAttenuation
        blending={THREE.AdditiveBlending}
        depthWrite={false}
      />
    </points>
  )
}

function HolographicRings({ state }: { state: string }) {
  const groupRef = useRef<THREE.Group>(null)
  const time = useRef(0)

  useFrame((_, delta) => {
    if (!groupRef.current) return
    time.current += delta
    const speed = state === 'idle' ? 0.15 : 0.4
    groupRef.current.rotation.y += delta * speed
    groupRef.current.rotation.x = Math.sin(time.current * 0.2) * 0.05
  })

  const ringColor = state === 'idle' ? '#10b981' : state === 'listening' ? '#fbbf24' : '#34d399'

  return (
    <group ref={groupRef}>
      {[0, 1, 2, 3].map((i) => {
        const radius = 2.0 + i * 0.5
        const tilt = (i / 4) * Math.PI
        const opacity = 1 - i * 0.15
        return (
          <group key={i} rotation={[tilt * 0.3, tilt * 0.2, 0]}>
            <mesh>
              <ringGeometry args={[radius - 0.01, radius, 96]} />
              <meshBasicMaterial color={ringColor} transparent opacity={opacity * 0.3} side={THREE.DoubleSide} depthWrite={false} />
            </mesh>
          </group>
        )
      })}
      {[0, 1, 2].map((i) => {
        const r = 1.6 + i * 0.45
        return (
          <group key={`inner-ring-${i}`} rotation={[Math.PI / 3 + i * 0.2, i * 0.5, 0]}>
            <mesh>
              <ringGeometry args={[r - 0.008, r, 64]} />
              <meshBasicMaterial color="#34d399" transparent opacity={0.15} side={THREE.DoubleSide} depthWrite={false} />
            </mesh>
          </group>
        )
      })}
    </group>
  )
}

function ScanningBeam({ state }: { state: string }) {
  const beamRef = useRef<THREE.Group>(null)

  useFrame((_, delta) => {
    if (!beamRef.current) return
    beamRef.current.rotation.z += delta * 0.5
  })

  if (state === 'idle') return null

  return (
    <group ref={beamRef}>
      <mesh>
        <planeGeometry args={[4.5, 0.15]} />
        <meshBasicMaterial color="#34d399" transparent opacity={0.15} side={THREE.DoubleSide} depthWrite={false} />
      </mesh>
    </group>
  )
}

function CoreGlow({ state }: { state: string }) {
  const glowRef = useRef<THREE.Mesh>(null)
  const time = useRef(0)

  useFrame((_, delta) => {
    if (!glowRef.current) return
    time.current += delta
    const t = time.current
    const pulse = state !== 'idle' ? 1 + Math.sin(t * 2) * 0.15 : 1
    glowRef.current.scale.setScalar(pulse)
    const mat = glowRef.current.material as THREE.MeshBasicMaterial
    mat.opacity = state !== 'idle' ? 0.3 + Math.sin(t * 2) * 0.1 : 0.15
  })

  return (
    <mesh ref={glowRef}>
      <sphereGeometry args={[0.3, 16, 16]} />
      <meshBasicMaterial color="#10b981" transparent opacity={0.2} depthWrite={false} />
    </mesh>
  )
}

function CenterCore() {
  return (
    <mesh>
      <sphereGeometry args={[0.12, 16, 16]} />
      <meshBasicMaterial color="#ffffff" />
    </mesh>
  )
}

export function JarvisCore3D({ state }: JarvisCore3DProps) {
  return (
    <div className="w-full h-full min-h-[300px]">
      <Canvas
        camera={{ position: [0, 0, 5] }}
        dpr={[1, 1.5]}
        performance={{ min: 0.5 }}
        gl={{ antialias: false, powerPreference: 'high-performance' }}
      >
        <ambientLight intensity={0.6} />
        <ParticleSphere count={4000} state={state} />
        <HolographicRings state={state} />
        <ScanningBeam state={state} />
        <CoreGlow state={state} />
        <CenterCore />
      </Canvas>
    </div>
  )
}
