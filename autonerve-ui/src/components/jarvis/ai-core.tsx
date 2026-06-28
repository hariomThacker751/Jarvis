'use client'

import { useRef, useEffect, useCallback } from 'react'

interface AiCoreProps {
  state: 'idle' | 'greeting' | 'listening' | 'planning' | 'thinking' | 'executing' | 'speaking' | 'completed'
}

interface Particle {
  angle: number
  radius: number
  ellipseRatio: number
  speed: number
  size: number
  opacity: number
  wobble: number
  wobbleSpeed: number
  bright: boolean
  hue: number
  burst: boolean
  burstLife: number
}

const CORE_TEAL = '#3BE0C0'
const CORE_BLUE = '#5BA4FF'
const CORE_LIGHT = '#4DE5FF'
const CORE_WHITE = '#F0F4FF'

const SVG_R = 280
const SVG_SIZE = SVG_R * 2

export function AiCore({ state }: AiCoreProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const containerRef = useRef<HTMLDivElement>(null)
  const svgRef = useRef<SVGSVGElement>(null)
  const particlesRef = useRef<Particle[]>([])
  const rafRef = useRef<number>(0)
  const mouseRef = useRef({ x: 0, y: 0, active: false })
  const wfBarsRef = useRef<SVGLineElement[]>([])

  // Initialize particles
  useEffect(() => {
    const count = 160
    particlesRef.current = Array.from({ length: count }, (_, i) => ({
      angle: Math.random() * Math.PI * 2,
      radius: 40 + Math.random() * 200,
      ellipseRatio: 0.15 + Math.random() * 0.25,
      speed: 0.0008 + Math.random() * 0.006,
      size: 0.3 + Math.random() * 2.5,
      opacity: 0.15 + Math.random() * 0.7,
      wobble: Math.random() * Math.PI * 2,
      wobbleSpeed: 0.005 + Math.random() * 0.03,
      bright: i % 4 === 0,
      hue: 165 + Math.random() * 40,
      burst: false,
      burstLife: 0,
    }))
  }, [])

  // Resize canvas
  const resize = useCallback(() => {
    const c = canvasRef.current
    if (!c) return
    const rect = c.parentElement!.getBoundingClientRect()
    const dpr = window.devicePixelRatio || 1
    c.width = rect.width * dpr
    c.height = rect.height * dpr
    c.style.width = `${rect.width}px`
    c.style.height = `${rect.height}px`
    const ctx = c.getContext('2d')!
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  }, [])

  // Canvas particle animation
  useEffect(() => {
    const c = canvasRef.current
    if (!c) return
    const ctx = c.getContext('2d')!
    resize()
    window.addEventListener('resize', resize)

    const speedMultMap: Record<string, number> = {
      idle: 1,
      greeting: 2.5,
      listening: 3.5,
      thinking: 2.8,
      executing: 2.2,
      speaking: 1.8,
      completed: 1,
    }

    function animate() {
      const w = c!.width / (window.devicePixelRatio || 1)
      const h = c!.height / (window.devicePixelRatio || 1)
      const cx = w / 2
      const cy = h / 2
      const t = Date.now() * 0.001

      ctx.clearRect(0, 0, w, h)

      const sm = speedMultMap[state] ?? 1
      const particles = particlesRef.current
      const isActive = state !== 'idle'

      // Color shift based on state
      const colorShift = isActive ? Math.sin(t * 0.3) * 30 + 30 : 0
      const baseHue = 165 + colorShift

      // Sort back to front
      const sorted = [...particles].sort((a, b) => {
        const ya = Math.sin(a.angle) * a.radius * a.ellipseRatio
        const yb = Math.sin(b.angle) * b.radius * b.ellipseRatio
        return ya - yb
      })

      // Triggers burst particles on state transitions
      if (isActive && Math.random() < 0.05) {
        const bp = sorted[Math.floor(Math.random() * sorted.length)]
        if (bp) {
          bp.burst = true
          bp.burstLife = 1
        }
      }

      // Collect positions for connection lines
      const positions: { x: number; y: number; s: number; depth: number }[] = []

      for (const p of sorted) {
        p.angle += p.speed * sm
        p.wobble += p.wobbleSpeed

        // Burst decay
        if (p.burst) {
          p.burstLife -= 0.02
          if (p.burstLife <= 0) { p.burst = false; p.burstLife = 0 }
        }

        const wobbleAmt = Math.sin(p.wobble) * 6
        let r = p.radius + wobbleAmt

        // Burst expansion
        if (p.burst) {
          r += p.burstLife * 30
        }

        let x = cx + Math.cos(p.angle) * r
        let y = cy + Math.sin(p.angle) * r * p.ellipseRatio

        // Mouse influence
        if (mouseRef.current.active) {
          const dx = mouseRef.current.x - x
          const dy = mouseRef.current.y - y
          const dist = Math.sqrt(dx * dx + dy * dy)
          if (dist < 80) {
            const force = (1 - dist / 80) * 0.4
            x -= dx * force
            y -= dy * force
          }
        }

        const depth = (Math.sin(p.angle) + 1) / 2
        const sizeMult = 0.25 + depth * 0.75
        const opacityMult = 0.15 + depth * 0.85

        positions.push({ x, y, s: p.size * sizeMult, depth })

        // Trails (more prominent when active)
        const trailOpacity = isActive ? 0.4 : 0.25
        for (let tl = 0; tl < (isActive ? 5 : 3); tl++) {
          const ta = p.angle - p.speed * sm * tl * 1.5
          const tx = cx + Math.cos(ta) * r
          const ty = cy + Math.sin(ta) * r * p.ellipseRatio
          const to = p.opacity * (1 - tl / (isActive ? 5 : 3)) * trailOpacity * opacityMult
          ctx.beginPath()
          ctx.arc(tx, ty, p.size * sizeMult * (1 - tl / (isActive ? 5 : 3)), 0, Math.PI * 2)
          ctx.fillStyle = `hsla(${baseHue + p.hue * 0.2}, 70%, 55%, ${to})`
          ctx.fill()
        }

        // Main particle
        const particleOpacity = p.burst ? Math.min(p.opacity * 1.5, 1) * opacityMult : p.opacity * opacityMult
        ctx.beginPath()
        ctx.arc(x, y, p.size * sizeMult * (p.burst ? 1.5 : 1), 0, Math.PI * 2)
        ctx.fillStyle = p.bright
          ? `hsla(${baseHue + 20}, 80%, 65%, ${particleOpacity})`
          : `hsla(${baseHue}, 70%, 50%, ${particleOpacity * 0.8})`
        ctx.fill()

        // Glow
        if ((p.bright || p.burst) && depth > 0.2) {
          const glowSize = p.burst ? p.size * 12 * sizeMult : p.size * 6 * sizeMult
          const glowOpacity = p.burst ? p.opacity * 0.7 * opacityMult : p.opacity * 0.4 * opacityMult
          const grad = ctx.createRadialGradient(x, y, 0, x, y, glowSize)
          grad.addColorStop(0, `hsla(${baseHue + 20}, 80%, 60%, ${glowOpacity})`)
          grad.addColorStop(1, `hsla(${baseHue + 20}, 80%, 60%, 0)`)
          ctx.beginPath()
          ctx.arc(x, y, glowSize, 0, Math.PI * 2)
          ctx.fillStyle = grad
          ctx.fill()
        }
      }

      // Connection lines between nearby particles (neural style)
      if (isActive) {
        for (let i = 0; i < positions.length; i += 2) {
          for (let j = i + 1; j < positions.length; j += 2) {
            const dx = positions[i].x - positions[j].x
            const dy = positions[i].y - positions[j].y
            const dist = Math.sqrt(dx * dx + dy * dy)
            if (dist < 50 && positions[i].depth > 0.3 && positions[j].depth > 0.3) {
              const alpha = (1 - dist / 50) * 0.08
              ctx.beginPath()
              ctx.moveTo(positions[i].x, positions[i].y)
              ctx.lineTo(positions[j].x, positions[j].y)
              ctx.strokeStyle = `hsla(${baseHue + 20}, 70%, 60%, ${alpha})`
              ctx.lineWidth = 0.5
              ctx.stroke()
            }
          }
        }
      }

      rafRef.current = requestAnimationFrame(animate)
    }

    rafRef.current = requestAnimationFrame(animate)
    return () => {
      cancelAnimationFrame(rafRef.current)
      window.removeEventListener('resize', resize)
    }
  }, [state, resize])

  // Waveform animation
  useEffect(() => {
    let raf: number

    function animateWaveform() {
      const t = Date.now() * 0.001
      const bars = wfBarsRef.current
      let hr = 4
      if (state === 'greeting') hr = 8 + Math.abs(Math.sin(t * 3)) * 16
      else if (state === 'listening') hr = 4 + 25 + Math.sin(t * 4) * 10
      else if (state === 'thinking') hr = 8 + Math.sin(t * 5) * 12
      else if (state === 'speaking') hr = 6 + Math.abs(Math.sin(t * 7)) * 20
      else if (state === 'completed') hr = 4 + Math.sin(t * 2) * 6
      else hr = 4 + Math.sin(t * 1.2) * 4

      for (let i = 0; i < bars.length; i++) {
        const bar = bars[i]
        if (!bar) continue
        const angle = (i / 80) * Math.PI * 2
      let height: number
      if (state === 'greeting') {
        height = 8 + Math.abs(Math.sin(t * 3 + i * 0.3)) * 16
      } else if (state === 'listening') {
        height = 4 + Math.random() * 25 + Math.sin(t * 4 + i * 0.3) * 10
      } else if (state === 'thinking') {
        height = 8 + Math.sin(t * 5 + i * 0.5) * 12
      } else if (state === 'speaking') {
        height = 6 + Math.abs(Math.sin(t * 7 + i * 0.4)) * 20
      } else if (state === 'completed') {
        height = 4 + Math.sin(t * 2 + i * 0.2) * 6
      } else {
        height = hr + Math.sin(t * 1.2 + i * 0.2) * 4
      }
        const baseR = 148
        const r2 = baseR + height
        bar.setAttribute('x2', String(Math.cos(angle) * r2))
        bar.setAttribute('y2', String(Math.sin(angle) * r2))
        bar.setAttribute('opacity', state === 'idle' ? '0.3' : '0.7')
      }
      raf = requestAnimationFrame(animateWaveform)
    }

    raf = requestAnimationFrame(animateWaveform)
    return () => cancelAnimationFrame(raf)
  }, [state])

  // Mouse interaction
  const handleMouseMove = useCallback((e: React.MouseEvent) => {
    const rect = containerRef.current!.getBoundingClientRect()
    const mx = e.clientX - rect.left
    const my = e.clientY - rect.top
    mouseRef.current = { x: mx, y: my, active: true }

    const cx = rect.width / 2
    const cy = rect.height / 2
    const dx = (mx - cx) / cx
    const dy = (my - cy) / cy
    if (svgRef.current) {
      svgRef.current.style.transform = `rotateY(${dx * 6}deg) rotateX(${-dy * 6}deg)`
    }
  }, [])

  const handleMouseLeave = useCallback(() => {
    mouseRef.current.active = false
    if (svgRef.current) svgRef.current.style.transform = ''
  }, [])

  // Tick marks
  const ticks = Array.from({ length: 90 }, (_, i) => {
    const angle = (i * 4 - 90) * (Math.PI / 180)
    const isLong = i % 9 === 0
    const r1 = SVG_R
    const r2 = isLong ? 265 : 272
    return (
      <line
        key={`tick-${i}`}
        x1={Math.cos(angle) * r1}
        y1={Math.sin(angle) * r1}
        x2={Math.cos(angle) * r2}
        y2={Math.sin(angle) * r2}
        stroke={isLong ? 'rgba(59, 224, 192, 0.5)' : 'rgba(59, 224, 192, 0.15)'}
        strokeWidth={isLong ? 1.2 : 0.6}
      />
    )
  })

  // Orbit nodes
  const orbitNodes = Array.from({ length: 12 }, (_, i) => {
    const angle = (i * 30) * (Math.PI / 180)
    const r = i % 3 === 0 ? 2.5 : 1.5
    const op = i % 3 === 0 ? '0.8' : '0.4'
    return (
      <circle
        key={`node-${i}`}
        cx={Math.cos(angle) * 242}
        cy={Math.sin(angle) * 242}
        r={r}
        fill={CORE_TEAL}
        opacity={op}
      />
    )
  })

  // Waveform bars
  const waveBars = Array.from({ length: 80 }, (_, i) => {
    const angle = (i / 80) * Math.PI * 2
    const r1 = 148
    return (
      <line
        key={`wf-${i}`}
        ref={(el) => { if (el) wfBarsRef.current[i] = el }}
        x1={Math.cos(angle) * r1}
        y1={Math.sin(angle) * r1}
        x2={Math.cos(angle) * (r1 + 6)}
        y2={Math.sin(angle) * (r1 + 6)}
        stroke={CORE_TEAL}
        strokeWidth={1.5}
        strokeLinecap="round"
        opacity={0.4}
      />
    )
  })

  // Data points (inner ring)
  const dataPoints = Array.from({ length: 30 }, (_, i) => {
    const angle = (i / 30) * Math.PI * 2
    const r = i % 4 === 0 ? 1.5 : 0.8
    const op = i % 4 === 0 ? '0.8' : '0.3'
    return (
      <circle
        key={`dp-${i}`}
        cx={Math.cos(angle) * 130}
        cy={Math.sin(angle) * 130}
        r={r}
        fill={CORE_TEAL}
        opacity={op}
      />
    )
  })

  // Light streaks
  const streaks = Array.from({ length: 8 }, (_, i) => {
    const angle = (i / 8) * Math.PI * 2
    return (
      <line
        key={`str-${i}`}
        x1={Math.cos(angle) * 75}
        y1={Math.sin(angle) * 75}
        x2={Math.cos(angle) * SVG_R}
        y2={Math.sin(angle) * SVG_R}
        stroke={CORE_TEAL}
        strokeWidth={0.4}
        opacity={0.08}
      />
    )
  })

  const stateClass = state === 'listening' || state === 'speaking'
    ? state
    : state === 'greeting' || state === 'thinking' || state === 'executing'
    ? 'thinking'
    : state === 'completed'
    ? 'listening'
    : 'idle'

  return (
    <div
      ref={containerRef}
      className={`ai-core-wrap relative w-full max-w-[580px] aspect-square mx-auto ${stateClass}`}
      onMouseMove={handleMouseMove}
      onMouseLeave={handleMouseLeave}
    >
      {/* Canvas particles */}
      <canvas
        ref={canvasRef}
        className="absolute inset-0 w-full h-full z-[1]"
      />

      {/* SVG Rings */}
      <svg
        ref={svgRef}
        className="ai-core-svg relative z-[2] w-full h-full"
        viewBox={`${-SVG_R} ${-SVG_R} ${SVG_SIZE} ${SVG_SIZE}`}
        style={{ transition: 'transform 0.4s cubic-bezier(0.22, 1, 0.36, 1)' }}
      >
        <defs>
          <radialGradient id="coreGrad" cx="35%" cy="35%">
            <stop offset="0%" stopColor={CORE_LIGHT} stopOpacity="1" />
            <stop offset="30%" stopColor={CORE_TEAL} stopOpacity="0.6" />
            <stop offset="70%" stopColor={CORE_BLUE} stopOpacity="0.15" />
            <stop offset="100%" stopColor={CORE_BLUE} stopOpacity="0" />
          </radialGradient>
          <radialGradient id="coreInner" cx="40%" cy="40%">
            <stop offset="0%" stopColor={CORE_WHITE} stopOpacity="1" />
            <stop offset="40%" stopColor={CORE_LIGHT} stopOpacity="0.6" />
            <stop offset="100%" stopColor={CORE_TEAL} stopOpacity="0" />
          </radialGradient>
          <linearGradient id="arcGrad" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor={CORE_TEAL} stopOpacity="0" />
            <stop offset="50%" stopColor={CORE_TEAL} stopOpacity="1" />
            <stop offset="100%" stopColor={CORE_TEAL} stopOpacity="0" />
          </linearGradient>
          <filter id="glow">
            <feGaussianBlur stdDeviation="3" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
          <filter id="glowStrong">
            <feGaussianBlur stdDeviation="6" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {/* Outer reticle */}
        <g className="ring-outer" style={{ transformOrigin: 'center', animation: 'spinCW 40s linear infinite' }}>
          <circle r={SVG_R} fill="none" stroke="rgba(59, 224, 192, 0.05)" strokeWidth="0.5" />
          <circle r={275} fill="none" stroke="rgba(59, 224, 192, 0.02)" strokeWidth="0.5" strokeDasharray="2 8" />
          {ticks}
          {/* Corner brackets */}
          <path d="M -260 -260 L -280 -260 L -280 -240" fill="none" stroke="rgba(59, 224, 192, 0.3)" strokeWidth="1" />
          <path d="M 260 -260 L 280 -260 L 280 -240" fill="none" stroke="rgba(59, 224, 192, 0.3)" strokeWidth="1" />
          <path d="M -260 260 L -280 260 L -280 240" fill="none" stroke="rgba(59, 224, 192, 0.3)" strokeWidth="1" />
          <path d="M 260 260 L 280 260 L 280 240" fill="none" stroke="rgba(59, 224, 192, 0.3)" strokeWidth="1" />
        </g>

        {/* Ring 2 - dashed orbit */}
        <g className="ring-2" style={{ transformOrigin: 'center', animation: 'spinCCW 30s linear infinite' }}>
          <circle r={242} fill="none" stroke="rgba(59, 224, 192, 0.1)" strokeWidth="0.6" strokeDasharray="1 5" />
          <circle r={238} fill="none" stroke="rgba(59, 224, 192, 0.04)" strokeWidth="0.5" />
          {orbitNodes}
        </g>

        {/* Ring 3 - energy arcs */}
        <g className="ring-3" style={{ transformOrigin: 'center', animation: 'spinCW 20s linear infinite' }}>
          <circle r={205} fill="none" stroke="rgba(59, 224, 192, 0.06)" strokeWidth="0.5" />
          <path d="M -205 0 A 205 205 0 0 1 -145 -145" fill="none" stroke="url(#arcGrad)" strokeWidth="2" strokeLinecap="round" filter="url(#glow)" />
          <path d="M 145 145 A 205 205 0 0 1 0 205" fill="none" stroke="url(#arcGrad)" strokeWidth="2" strokeLinecap="round" filter="url(#glow)" />
          <path d="M 0 -205 A 205 205 0 0 1 145 -145" fill="none" stroke="url(#arcGrad)" strokeWidth="1.5" strokeLinecap="round" opacity="0.6" filter="url(#glow)" />
          <path d="M -145 145 A 205 205 0 0 1 -205 0" fill="none" stroke="url(#arcGrad)" strokeWidth="1.5" strokeLinecap="round" opacity="0.6" filter="url(#glow)" />
        </g>

        {/* Ring 4 */}
        <g className="ring-4" style={{ transformOrigin: 'center', animation: 'spinCCW 15s linear infinite' }}>
          <circle r={180} fill="none" stroke="rgba(59, 224, 192, 0.08)" strokeWidth="0.5" strokeDasharray="8 4" />
          <circle r={175} fill="none" stroke="rgba(59, 224, 192, 0.04)" strokeWidth="0.5" />
        </g>

        {/* Waveform */}
        <g>{waveBars}</g>

        {/* Inner ring */}
        <g className="ring-inner" style={{ transformOrigin: 'center', animation: 'spinCW 10s linear infinite' }}>
          <circle r={130} fill="none" stroke="rgba(59, 224, 192, 0.12)" strokeWidth="0.5" />
          {dataPoints}
        </g>

        {/* Light streaks */}
        <g opacity="0.25">{streaks}</g>

        {/* Radar sweep */}
        <g className="scan-line" style={{ transformOrigin: 'center', animation: 'scanRotate 4s linear infinite' }}>
          <path d={`M 0 0 L ${SVG_R} 0 A ${SVG_R} ${SVG_R} 0 0 1 ${SVG_R * 0.86} ${SVG_R * 0.5} Z`} fill="url(#coreGrad)" opacity="0.04" />
          <line x1="0" y1="0" x2={SVG_R} y2="0" stroke="rgba(59, 224, 192, 0.35)" strokeWidth="1" strokeLinecap="round" />
          <circle cx={SVG_R} cy="0" r="2" fill={CORE_LIGHT} filter="url(#glow)" />
        </g>

        {/* Reactor core */}
        <g className="core-orb-outer" style={{ transformOrigin: 'center', animation: 'breathe 4.5s ease-in-out infinite' }}>
          <circle r="62" fill="url(#coreGrad)" filter="url(#glowStrong)" />
          <circle r="48" fill="none" stroke="rgba(59, 224, 192, 0.25)" strokeWidth="0.5" />
        </g>

        {/* Triangles */}
        <g className="triangle-spin-1" style={{ transformOrigin: 'center', animation: 'spinCW 12s linear infinite' }}>
          <polygon points="0,-42 36.3,21 -36.3,21" fill="none" stroke="rgba(59, 224, 192, 0.4)" strokeWidth="0.8" filter="url(#glow)" />
        </g>
        <g className="triangle-spin-2" style={{ transformOrigin: 'center', animation: 'spinCCW 8s linear infinite' }}>
          <polygon points="0,42 -36.3,-21 36.3,-21" fill="none" stroke="rgba(59, 224, 192, 0.3)" strokeWidth="0.8" filter="url(#glow)" />
        </g>

        {/* Hexagon */}
        <g className="hexagon-spin" style={{ transformOrigin: 'center', animation: 'spinCW 25s linear infinite' }}>
          <polygon points="0,-32 27.7,-16 27.7,16 0,32 -27.7,16 -27.7,-16" fill="none" stroke="rgba(59, 224, 192, 0.5)" strokeWidth="0.8" />
        </g>

        {/* Inner core */}
        <g className="core-orb-inner" style={{ transformOrigin: 'center', animation: 'breatheInner 3s ease-in-out infinite' }}>
          <circle r="28" fill="url(#coreInner)" />
          <circle r="18" fill="none" stroke="rgba(59, 224, 192, 0.4)" strokeWidth="0.5" />
          <circle r="8" fill={CORE_WHITE} opacity="0.95" filter="url(#glow)" />
        </g>
      </svg>
    </div>
  )
}
