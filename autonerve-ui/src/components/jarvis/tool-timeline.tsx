'use client'

import { motion, AnimatePresence } from 'framer-motion'

interface ToolStep {
  tool: string
  thought: string
  ok: boolean
}

interface ToolTimelineProps {
  steps: ToolStep[]
  isActive: boolean
}

const TOOL_LABELS: Record<string, string> = {
  play_media: 'Play Media',
  open_browser: 'Open Browser',
  automate_browser: 'Browser Automation',
  browser_navigate: 'Navigate',
  browser_click: 'Click Element',
  browser_type: 'Type Text',
  browser_extract: 'Extract Page',
  browser_screenshot: 'Screenshot',
  launch_app: 'Launch App',
  run_python: 'Execute Code',
  write_file: 'Write File',
  read_file: 'Read File',
  list_dir: 'List Directory',
  http_get: 'HTTP Request',
  web_search: 'Web Search',
  shell: 'Shell Command',
  ask_human: 'Ask Human',
  send_whatsapp: 'Send WhatsApp',
  post_linkedin: 'Post LinkedIn',
  research_person: 'Research Person',
  find_founders: 'Find Founders',
  extract_data: 'Extract Data',
  finish: 'Complete',
}

export function ToolTimeline({ steps, isActive }: ToolTimelineProps) {
  if (steps.length === 0 && !isActive) return null

  return (
    <div className="flex flex-col">
      <AnimatePresence>
        {steps.map((step, i) => (
          <motion.div
            key={`${step.tool}-${i}`}
            initial={{ opacity: 0, x: -8, height: 0 }}
            animate={{ opacity: 1, x: 0, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.2, delay: i * 0.03 }}
            className="relative flex items-start gap-3 pl-3 py-1.5"
          >
            {/* Vertical connector line */}
            {i < steps.length - 1 && (
              <div className="absolute left-[17px] top-5 bottom-0 w-px bg-glass-stroke" />
            )}
            {/* Status dot */}
            <div className={`mt-0.5 w-3 h-3 rounded-full border-2 flex-none ${
              step.ok
                ? 'border-accent-teal bg-accent-teal/20'
                : 'border-accent-coral bg-accent-coral/20'
            }`} />
            {/* Content */}
            <div className="flex-1 min-w-0 pb-1">
              <div className="flex items-center gap-2">
                <span className="text-[12px] font-mono font-medium text-text-secondary">
                  {TOOL_LABELS[step.tool] || step.tool}
                </span>
                <span className={`text-[9px] px-1.5 py-0.5 rounded font-mono ${
                  step.ok
                    ? 'bg-accent-teal/10 text-accent-teal'
                    : 'bg-accent-coral/10 text-accent-coral'
                }`}>
                  {step.ok ? 'OK' : 'FAIL'}
                </span>
              </div>
              {step.thought && (
                <p className="text-[10px] text-text-tertiary mt-0.5 leading-relaxed">{step.thought}</p>
              )}
            </div>
          </motion.div>
        ))}
        {isActive && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            className="flex items-center gap-3 pl-3 py-2"
          >
            <div className="w-3 h-3 rounded-full bg-accent-amber animate-pulse flex-none" />
            <span className="text-[11px] text-accent-amber font-mono">Executing...</span>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
