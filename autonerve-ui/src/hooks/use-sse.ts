'use client'

import { useEffect, useRef, useCallback } from 'react'
import type { SSEEvent } from '@/lib/types'

export function useSSE(onEvent: (type: string, data: any) => void) {
  const esRef = useRef<EventSource | null>(null)
  const onEventRef = useRef(onEvent)
  onEventRef.current = onEvent

  useEffect(() => {
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null
    let mounted = true

    function connect() {
      if (!mounted) return
      if (esRef.current) esRef.current.close()

      const es = new EventSource('/api/events')
      esRef.current = es

      es.onopen = () => {
        if (!mounted) { es.close(); return }
      }

      es.onerror = () => {
        es.close()
        esRef.current = null
        if (mounted) {
          reconnectTimer = setTimeout(connect, 5000)
        }
      }

      es.onmessage = (ev) => {
        if (!mounted) return
        try {
          const msg: SSEEvent = JSON.parse(ev.data)
          onEventRef.current(msg.type, msg.data)
        } catch { /* ignore parse errors */ }
      }
    }

    connect()

    return () => {
      mounted = false
      if (reconnectTimer) clearTimeout(reconnectTimer)
      if (esRef.current) {
        esRef.current.close()
        esRef.current = null
      }
    }
  }, [])
}
