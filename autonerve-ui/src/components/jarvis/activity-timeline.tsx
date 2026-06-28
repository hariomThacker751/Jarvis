'use client'

import { useEffect, useRef } from 'react'
import { motion } from 'framer-motion'
import { Clock, Activity, CheckCircle2, AlertCircle, Mic, Cpu } from 'lucide-react'

export interface Activity {
  id: string
  title: string
  meta: string
  type: 'default' | 'success' | 'warning' | 'info'
}

interface ActivityTimelineProps {
  activities: Activity[]
}

const TYPE_CONFIG = {
  default: { color: 'bg-accent-teal', shadow: 'rgba(59,224,192,0.4)' },
  success: { color: 'bg-accent-teal', shadow: 'rgba(59,224,192,0.4)' },
  warning: { color: 'bg-accent-amber', shadow: 'rgba(255,184,77,0.4)' },
  info: { color: 'bg-accent-blue', shadow: 'rgba(91,164,255,0.4)' },
}

const TYPE_ICONS = {
  default: Activity,
  success: CheckCircle2,
  warning: AlertCircle,
  info: Mic,
}

export function ActivityTimeline({ activities }: ActivityTimelineProps) {
  const listRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (listRef.current) {
      listRef.current.scrollTop = 0
    }
  }, [activities.length])

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center gap-2 px-4 py-3 border-b border-glass-stroke">
        <Cpu size={12} className="text-accent-teal drop-shadow-[0_0_3px_rgba(59,224,192,0.5)]" />
        <span className="text-[10px] font-semibold tracking-wider uppercase text-text-secondary">Activity</span>
        <div className="flex items-center gap-1.5 ml-auto">
          <span className="w-1.5 h-1.5 rounded-full bg-accent-teal shadow-[0_0_4px_rgba(59,224,192,0.5)]" />
          <span className="text-[9px] font-mono text-accent-teal">Live</span>
        </div>
      </div>
      <div ref={listRef} className="flex-1 overflow-y-auto px-4 py-2">
        {activities.length === 0 ? (
          <div className="flex flex-col items-center justify-center h-full gap-2">
            <Clock size={16} className="text-text-tertiary/40" />
            <p className="text-[11px] text-text-tertiary/50 font-mono">No activity yet</p>
          </div>
        ) : (
          <div className="relative">
            {/* Vertical line */}
            <div className="absolute left-[9px] top-2 bottom-2 w-px bg-glass-stroke" />
            {activities.map((a, i) => {
                const cfg = TYPE_CONFIG[a.type]
                const Icon = TYPE_ICONS[a.type]
                return (
                  <motion.div
                    key={a.id}
                    initial={{ opacity: 0, x: -8 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ duration: 0.25, delay: i === 0 ? 0 : 0.05 }}
                    className="relative flex items-start gap-3 pb-3 group"
                  >
                    <div className={`relative z-[1] w-[18px] flex items-center justify-center`}>
                      <div className={`w-[7px] h-[7px] rounded-full ${cfg.color} shadow-[0_0_6px_var(--tw-shadow-color)]`}
                        style={{ boxShadow: `0 0 6px ${cfg.shadow}` }}
                      />
                    </div>
                    <div className="flex-1 min-w-0 pt-0.5">
                      <p className="text-[11.5px] text-text-primary leading-snug">{a.title}</p>
                      <p className="text-[9px] font-mono text-text-tertiary mt-0.5 flex items-center gap-1.5">
                        <Clock size={8} className="inline" />
                        {a.meta}
                      </p>
                    </div>
                  </motion.div>
                )
              })}
          </div>
        )}
      </div>
    </div>
  )
}
