'use client'

import { useEffect, useRef, useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { toast } from 'sonner'
import { runCommand } from '@/lib/api'
import { emitRefresh } from '@/hooks/use-refresh'

const HINTS = [
  'remind me to submit the proposal tomorrow',
  'research the best vector DBs for on-device RAG',
  'schedule a sync with Hash on friday',
  "what's on my week",
  'idea: a relationship graph for contacts',
  'what do you know about me?',
]

interface CommandPaletteProps {
  open: boolean
  onClose: () => void
}

export function CommandPalette({ open, onClose }: CommandPaletteProps) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (open) {
      setText('')
      setTimeout(() => inputRef.current?.focus(), 30)
    }
  }, [open])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && open) onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  async function submit() {
    const t = text.trim()
    if (!t || busy) return
    setBusy(true)
    try {
      const res = await runCommand(t)
      toast.success(res.message || `Routed: ${res.route}`)
      emitRefresh()
      onClose()
    } catch (e: any) {
      toast.error(e?.message || 'Command failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="fixed inset-0 z-50 flex items-start justify-center pt-[14vh] px-4"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onMouseDown={onClose}
          style={{ background: 'rgba(4,7,18,0.55)', backdropFilter: 'blur(6px)' }}
        >
          <motion.div
            className="glass w-full max-w-[640px] p-3"
            initial={{ opacity: 0, y: -16, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -16, scale: 0.98 }}
            transition={{ duration: 0.18 }}
            onMouseDown={(e) => e.stopPropagation()}
          >
            <div className="flex items-center gap-3 px-3 py-2">
              <span className="text-accent-teal text-lg font-bold">⌘</span>
              <input
                ref={inputRef}
                value={text}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') submit() }}
                placeholder="Tell Autonerve what to do…  (add a task, research, schedule, ask)"
                className="flex-1 bg-transparent outline-none text-[15px] text-text-primary placeholder:text-text-tertiary"
              />
              {busy && <span className="text-xs text-text-tertiary">working…</span>}
            </div>
            <div className="border-t border-glass-stroke mt-1 pt-2 px-3 pb-1">
              <div className="text-[10px] uppercase tracking-wide text-text-tertiary mb-1.5">Try</div>
              <div className="flex flex-col gap-0.5">
                {HINTS.map((h) => (
                  <button
                    key={h}
                    onMouseDown={(e) => { e.preventDefault(); setText(h); inputRef.current?.focus() }}
                    className="text-left text-[13px] text-text-secondary hover:text-white px-2 py-1 rounded-lg hover:bg-brand-soft transition-colors"
                  >
                    {h}
                  </button>
                ))}
              </div>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}
