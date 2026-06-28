'use client'

import { motion } from 'framer-motion'

interface ThinkingIndicatorProps {
  status: 'idle' | 'greeting' | 'listening' | 'planning' | 'thinking' | 'researching' | 'executing' | 'speaking' | 'completed' | 'waiting'
  toolName?: string
}

const STATUS_CONFIG: Record<string, { label: string; color: string; dots: number }> = {
  idle: { label: 'Awaiting command', color: 'bg-accent-teal', dots: 0 },
  greeting: { label: 'Greeting', color: 'bg-accent-teal', dots: 2 },
  listening: { label: 'Listening', color: 'bg-accent-coral', dots: 3 },
  planning: { label: 'Planning', color: 'bg-accent-blue', dots: 2 },
  thinking: { label: 'Planning', color: 'bg-accent-teal', dots: 3 },
  researching: { label: 'Researching', color: 'bg-accent-blue', dots: 3 },
  executing: { label: 'Executing', color: 'bg-accent-amber', dots: 2 },
  speaking: { label: 'Responding', color: 'bg-accent-teal', dots: 1 },
  completed: { label: 'Completed', color: 'bg-accent-teal', dots: 0 },
  waiting: { label: 'Awaiting approval', color: 'bg-text-tertiary', dots: 0 },
}

export function ThinkingIndicator({ status, toolName }: ThinkingIndicatorProps) {
  const config = STATUS_CONFIG[status] || STATUS_CONFIG.idle

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      className="flex items-center gap-2"
    >
      <div className="flex items-center gap-1">
        {Array.from({ length: config.dots }).map((_, i) => (
          <motion.span
            key={i}
            className={`w-2 h-2 rounded-full ${config.color}`}
            animate={{
              opacity: [0.3, 1, 0.3],
              scale: [0.8, 1.2, 0.8],
            }}
            transition={{
              duration: 1.2,
              repeat: Infinity,
              delay: i * 0.2,
              ease: 'easeInOut',
            }}
          />
        ))}
      </div>
      <span className="text-[11px] font-medium text-text-secondary font-mono">
        [{config.label}]
        {toolName && (
          <span className="text-accent-teal/70 ml-1">::{toolName}</span>
        )}
      </span>
    </motion.div>
  )
}
