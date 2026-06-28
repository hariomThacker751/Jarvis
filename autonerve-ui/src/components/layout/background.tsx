'use client'

import { useEffect, useRef } from 'react'

export function Background({ hidden }: { hidden?: boolean }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    if (hidden) return
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    let w = 0, h = 0, dpr = Math.min(window.devicePixelRatio || 1, 2)
    const points: { x: number; y: number; z: number }[] = []
    const COUNT = window.innerWidth < 820 ? 70 : 130
    const R = () => Math.min(w, h) * 0.42
    let rotY = 0, rotX = 0.5, tX = 0, tY = 0
    let animId = 0

    function resize() {
      w = canvas!.width = window.innerWidth
      h = canvas!.height = window.innerHeight
      canvas!.width = w * dpr
      canvas!.height = h * dpr
      ctx!.setTransform(dpr, 0, 0, dpr, 0, 0)
    }

    function build() {
      points.length = 0
      for (let i = 0; i < COUNT; i++) {
        const phi = Math.acos(1 - (2 * (i + 0.5)) / COUNT)
        const theta = Math.PI * (1 + Math.sqrt(5)) * i
        const rr = 0.65 + Math.random() * 0.35
        points.push({
          x: Math.sin(phi) * Math.cos(theta) * rr,
          y: Math.cos(phi) * rr,
          z: Math.sin(phi) * Math.sin(theta) * rr,
        })
      }
    }

    const mousemove = (e: MouseEvent) => {
      tX = (e.clientX / window.innerWidth - 0.5) * 0.6
      tY = (e.clientY / window.innerHeight - 0.5) * 0.4
    }
    window.addEventListener('mousemove', mousemove)

    function frame() {
      ctx!.clearRect(0, 0, w, h)
      rotY += 0.0012
      const rxx = rotX + tY
      const cx = w * 0.62, cy = h * 0.42, r = R(), focal = 2.2
      const cosY = Math.cos(rotY + tX), sinY = Math.sin(rotY + tX)
      const cosX = Math.cos(rxx), sinX = Math.sin(rxx)

      const proj = points.map(p => {
        let x = p.x * cosY - p.z * sinY
        let z = p.x * sinY + p.z * cosY
        let y = p.y * cosX - z * sinX
        z = p.y * sinX + z * cosX
        const s = focal / (focal + z)
        return { sx: cx + x * r * s, sy: cy + y * r * s, depth: z, s }
      })

      // Connections
      for (let i = 0; i < proj.length; i++) {
        for (let j = i + 1; j < proj.length; j++) {
          const dx = proj[i].sx - proj[j].sx, dy = proj[i].sy - proj[j].sy
          const d2 = dx * dx + dy * dy
          if (d2 < 8000) {
            const a = (1 - d2 / 8000) * 0.15 * ((proj[i].s + proj[j].s) / 2)
            ctx!.strokeStyle = `rgba(124,92,255,${a})`
            ctx!.lineWidth = 0.5
            ctx!.beginPath()
            ctx!.moveTo(proj[i].sx, proj[i].sy)
            ctx!.lineTo(proj[j].sx, proj[j].sy)
            ctx!.stroke()
          }
        }
      }

      // Points
      proj.sort((a, b) => a.depth - b.depth)
      for (const p of proj) {
        const alpha = 0.3 + (p.depth + 1) * 0.3
        const size = 0.7 + p.s * 1.7
        const grad = ctx!.createRadialGradient(p.sx, p.sy, 0, p.sx, p.sy, size * 3)
        grad.addColorStop(0, `rgba(124,92,255,${Math.min(alpha, 0.85)})`)
        grad.addColorStop(1, 'rgba(124,92,255,0)')
        ctx!.fillStyle = grad
        ctx!.beginPath()
        ctx!.arc(p.sx, p.sy, size * 3, 0, Math.PI * 2)
        ctx!.fill()
      }

      animId = requestAnimationFrame(frame)
    }

    resize()
    build()
    window.addEventListener('resize', resize)
    animId = requestAnimationFrame(frame)

    return () => {
      cancelAnimationFrame(animId)
      window.removeEventListener('mousemove', mousemove)
      window.removeEventListener('resize', resize)
    }
  }, [hidden])

  if (hidden) return null

  return (
    <>
      <canvas ref={canvasRef} id="bg-canvas" aria-hidden="true" className="fixed inset-0 z-0 w-full h-full block pointer-events-none" />
      <div className="aurora" aria-hidden="true">
        <span className="aurora-blob" style={{ width: '52vw', height: '52vw', left: '-12vw', top: '-16vw', background: 'radial-gradient(circle at 30% 30%, #5d3bff, transparent 60%)' }} />
        <span className="aurora-blob" style={{ width: '46vw', height: '46vw', right: '-14vw', top: '8vw', background: 'radial-gradient(circle at 60% 40%, #9b4dff, transparent 60%)', animationDelay: '-8s' }} />
        <span className="aurora-blob" style={{ width: '40vw', height: '40vw', left: '28vw', bottom: '-20vw', background: 'radial-gradient(circle at 50% 50%, #3be0c0, transparent 62%)', animationDelay: '-16s' }} />
      </div>
      <div className="grain" aria-hidden="true" />
    </>
  )
}
