'use client'

import { useEffect } from 'react'

const EVT = 'autonerve:refresh'

/** Broadcast a global refresh so any mounted surface refetches its data. */
export function emitRefresh() {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(EVT))
  }
}

/** Subscribe a callback to the global refresh signal. */
export function useRefreshSignal(cb: () => void) {
  useEffect(() => {
    const handler = () => cb()
    window.addEventListener(EVT, handler)
    return () => window.removeEventListener(EVT, handler)
  }, [cb])
}
