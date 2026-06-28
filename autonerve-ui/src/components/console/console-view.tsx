'use client'

import { useEffect, useRef } from 'react'
import { timeShort } from '@/lib/utils'

interface ConsoleViewProps {
  logs: any[]
}

export function ConsoleView({ logs }: ConsoleViewProps) {
  const bottomRef = useRef<HTMLDivElement>(null)
  const containerRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (bottomRef.current) {
      const container = containerRef.current
      if (!container) return
      const atBottom = container.scrollHeight - container.scrollTop - container.clientHeight < 100
      if (atBottom) {
        bottomRef.current.scrollIntoView({ behavior: 'smooth' })
      }
    }
  }, [logs])

  return (
    <div className="card flex flex-col">
      <div className="card-head">
        <h3 className="card-title">Live console</h3>
        <div className="flex items-center gap-3">
          <span className="w-2 h-2 rounded-full bg-accent-teal shadow-[0_0_0_4px_rgba(59,224,192,0.15)] animate-pulse-soft" />
          <span className="text-xs text-text-tertiary">{logs.length} events</span>
        </div>
      </div>
      <div ref={containerRef} className="console" style={{ height: '55vh' }}>
        {logs.length === 0 ? (
          <p className="text-text-tertiary italic font-sans">Waiting for log events...</p>
        ) : (
          logs.map((entry, i) => {
            const level = (entry.level || 'INFO').toUpperCase()
            return (
              <div key={i} className={`log-line ${level}`}>
                <span className="log-time">{timeShort(entry.ts)}</span>
                <span className="log-level">{level}</span>
                <span className="log-message">{entry.message || ''}</span>
              </div>
            )
          })
        )}
        <div ref={bottomRef} />
      </div>
    </div>
  )
}
