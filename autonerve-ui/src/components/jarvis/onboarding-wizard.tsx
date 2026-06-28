'use client'

import { useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'

interface OnboardingWizardProps {
  onComplete: () => void
}

type Step =
  | 'welcome'
  | 'voice-model'
  | 'personality'
  | 'permissions'
  | 'quick-start'

interface VoiceModel {
  id: string
  name: string
  desc: string
}

interface Personality {
  id: string
  name: string
  desc: string
  style: string
}

const VOICE_MODELS: VoiceModel[] = [
  { id: 'meera', name: 'Meera', desc: 'Professional, clear' },
  { id: 'neel', name: 'Neel', desc: 'Deep, authoritative' },
  { id: 'pavithra', name: 'Pavithra', desc: 'Warm, friendly' },
  { id: 'aravind', name: 'Aravind', desc: 'Calm, measured' },
]

const PERSONALITIES: Personality[] = [
  { id: 'chief-of-staff', name: 'Chief of Staff', desc: 'Professional, direct', style: 'Efficient executive support' },
  { id: 'engineer', name: 'Engineer', desc: 'Technical, precise', style: 'Clear technical communication' },
  { id: 'analyst', name: 'Analyst', desc: 'Methodical, detailed', style: 'Thorough analysis with context' },
  { id: 'assistant', name: 'Assistant', desc: 'Helpful, concise', style: 'Quick, actionable responses' },
]

const TOOLS = [
  { id: 'browser', label: 'Browser Automation', desc: 'Navigate, click, type, extract' },
  { id: 'shell', label: 'Shell Commands', desc: 'Run terminal commands' },
  { id: 'code', label: 'Code Execution', desc: 'Run Python and scripts' },
  { id: 'files', label: 'File System', desc: 'Read, write, manage files' },
  { id: 'search', label: 'Web Search', desc: 'Search and research topics' },
  { id: 'social', label: 'Social Actions', desc: 'WhatsApp, LinkedIn posting' },
]

const STEP_TOTAL = 5

export function OnboardingWizard({ onComplete }: OnboardingWizardProps) {
  const [step, setStep] = useState<Step>('welcome')
  const [stepIdx, setStepIdx] = useState(0)
  const [selectedVoice, setSelectedVoice] = useState('meera')
  const [selectedPersonality, setSelectedPersonality] = useState('chief-of-staff')
  const [permissions, setPermissions] = useState<Record<string, 'allow' | 'ask' | 'deny'>>({
    browser: 'ask',
    shell: 'ask',
    code: 'ask',
    files: 'allow',
    search: 'allow',
    social: 'ask',
  })

  const next = () => {
    const steps: Step[] = ['welcome', 'voice-model', 'personality', 'permissions', 'quick-start']
    if (stepIdx < steps.length - 1) {
      setStepIdx(i => i + 1)
      setStep(steps[stepIdx + 1])
    }
  }

  const prev = () => {
    const steps: Step[] = ['welcome', 'voice-model', 'personality', 'permissions', 'quick-start']
    if (stepIdx > 0) {
      setStepIdx(i => i - 1)
      setStep(steps[stepIdx - 1])
    }
  }

  const togglePermission = (id: string) => {
    setPermissions(p => ({
      ...p,
      [id]: p[id] === 'allow' ? 'ask' : p[id] === 'ask' ? 'deny' : 'allow',
    }))
  }

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      className="flex flex-col h-full bg-backdrop"
    >
      {/* Header */}
      <div className="px-6 py-4 border-b border-glass-stroke">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-[16px] font-mono font-bold text-text-primary">Initialize Jarvis</h2>
          <span className="text-[11px] font-mono text-text-tertiary">Step {stepIdx + 1} / {STEP_TOTAL}</span>
        </div>
        {/* Progress bar */}
        <div className="flex gap-1">
          {Array.from({ length: STEP_TOTAL }).map((_, i) => (
            <div
              key={i}
              className={`h-1 flex-1 rounded-full transition-colors ${
                i <= stepIdx ? 'bg-accent-teal' : 'bg-glass-stroke'
              }`}
            />
          ))}
        </div>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-y-auto px-6 py-6">
        <AnimatePresence mode="wait">
          <motion.div
            key={step}
            initial={{ opacity: 0, x: 12 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: -12 }}
          >
            {step === 'welcome' && (
              <div className="space-y-4">
                <p className="text-[24px] font-mono font-bold text-text-primary">J.A.R.V.I.S.</p>
                <p className="text-[13px] text-text-secondary font-mono leading-relaxed">
                  Execution Engine · AI Chief of Staff
                </p>
                <p className="text-[12px] text-text-tertiary font-mono leading-relaxed">
                  Voice-commanded agentic command center. I execute tasks, control your browser,
                  search the web, manage files, and coordinate multi-step operations.
                </p>
                <div className="grid grid-cols-2 gap-2 mt-4">
                  {[
                    { label: 'Voice-First', desc: 'Push-to-talk activation' },
                    { label: '25+ Tools', desc: 'Browser, shell, code, search' },
                    { label: 'Autonomous', desc: 'Task planning & execution' },
                    { label: 'Secure', desc: 'Per-tool permission control' },
                  ].map(f => (
                    <div key={f.label} className="border border-glass-stroke rounded-lg px-3 py-2.5 bg-white/[0.03]">
                      <p className="text-[12px] font-mono font-semibold text-text-primary">{f.label}</p>
                      <p className="text-[10px] font-mono text-text-tertiary mt-0.5">{f.desc}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {step === 'voice-model' && (
              <div className="space-y-3">
                <p className="text-[13px] font-mono font-semibold text-text-primary">Select Voice Model</p>
                <p className="text-[11px] text-text-tertiary font-mono">Choose Jarvis&apos;s speaking voice (requires Sarvam AI API key)</p>
                <div className="space-y-2 mt-3">
                  {VOICE_MODELS.map(v => (
                    <button
                      key={v.id}
                      onClick={() => setSelectedVoice(v.id)}
                      className={`w-full text-left px-4 py-3 rounded-lg border transition-all ${
                        selectedVoice === v.id
                          ? 'border-accent-teal/40 bg-accent-teal/5'
                          : 'border-glass-stroke bg-glass hover:bg-white/[0.08]'
                      }`}
                    >
                      <p className="text-[13px] font-mono font-medium text-text-primary">{v.name}</p>
                      <p className="text-[11px] font-mono text-text-tertiary mt-0.5">{v.desc}</p>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {step === 'personality' && (
              <div className="space-y-3">
                <p className="text-[13px] font-mono font-semibold text-text-primary">Communication Style</p>
                <p className="text-[11px] text-text-tertiary font-mono">How Jarvis presents information and interacts</p>
                <div className="space-y-2 mt-3">
                  {PERSONALITIES.map(p => (
                    <button
                      key={p.id}
                      onClick={() => setSelectedPersonality(p.id)}
                      className={`w-full text-left px-4 py-3 rounded-lg border transition-all ${
                        selectedPersonality === p.id
                          ? 'border-accent-teal/40 bg-accent-teal/5'
                          : 'border-glass-stroke bg-glass hover:bg-white/[0.08]'
                      }`}
                    >
                      <p className="text-[13px] font-mono font-medium text-text-primary">{p.name}</p>
                      <p className="text-[11px] font-mono text-text-tertiary mt-0.5">{p.desc}</p>
                      <p className="text-[10px] font-mono text-accent-teal/60 mt-1 italic">&ldquo;{p.style}&rdquo;</p>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {step === 'permissions' && (
              <div className="space-y-3">
                <p className="text-[13px] font-mono font-semibold text-text-primary">Tool Permissions</p>
                <p className="text-[11px] text-text-tertiary font-mono">Set default access for each tool category</p>
                <div className="space-y-2 mt-3">
                  {TOOLS.map(t => (
                    <button
                      key={t.id}
                      onClick={() => togglePermission(t.id)}
                      className="w-full flex items-center justify-between px-4 py-3 rounded-lg border border-glass-stroke bg-glass hover:bg-white/[0.08]"
                    >
                      <div>
                        <p className="text-[12px] font-mono font-medium text-text-primary">{t.label}</p>
                        <p className="text-[10px] font-mono text-text-tertiary">{t.desc}</p>
                      </div>
                      <span className={`text-[10px] font-mono px-2 py-1 rounded ${
                        permissions[t.id] === 'allow' ? 'bg-accent-teal/10 text-accent-teal' :
                        permissions[t.id] === 'ask' ? 'bg-accent-amber/10 text-accent-amber' :
                        'bg-accent-coral/10 text-accent-coral'
                      }`}>
                        {permissions[t.id] === 'allow' ? 'Auto' : permissions[t.id] === 'ask' ? 'Ask Me' : 'Deny'}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {step === 'quick-start' && (
              <div className="space-y-4">
                <p className="text-[13px] font-mono font-semibold text-text-primary">Ready</p>
                <p className="text-[11px] text-text-tertiary font-mono leading-relaxed">
                  Jarvis is configured and ready. You can always change these settings later.
                </p>
                <div className="border border-glass-stroke rounded-lg px-4 py-3 bg-white/[0.03] space-y-2">
                  <p className="text-[10px] font-mono font-semibold text-text-tertiary tracking-wider uppercase">Configuration Summary</p>
                  <div className="space-y-1">
                    <p className="text-[11px] font-mono text-text-secondary">
                      <span className="text-text-tertiary">Voice:</span> {VOICE_MODELS.find(v => v.id === selectedVoice)?.name}
                    </p>
                    <p className="text-[11px] font-mono text-text-secondary">
                      <span className="text-text-tertiary">Style:</span> {PERSONALITIES.find(p => p.id === selectedPersonality)?.name}
                    </p>
                    <p className="text-[11px] font-mono text-text-secondary">
                      <span className="text-text-tertiary">Tools:</span> {Object.values(permissions).filter(p => p === 'allow').length} auto · {Object.values(permissions).filter(p => p === 'ask').length} ask · {Object.values(permissions).filter(p => p === 'deny').length} deny
                    </p>
                  </div>
                </div>
                <p className="text-[11px] text-text-tertiary font-mono">
                  Try: &ldquo;Research the latest AI news&rdquo; or &ldquo;Open browser and navigate to GitHub&rdquo;
                </p>
              </div>
            )}
          </motion.div>
        </AnimatePresence>
      </div>

      {/* Footer */}
      <div className="flex items-center justify-between px-6 py-4 border-t border-glass-stroke">
        <button
          onClick={prev}
          disabled={stepIdx === 0}
          className="px-4 py-2 text-[12px] font-mono text-text-secondary hover:text-text-primary disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
        >
          ← Back
        </button>
        <button
          onClick={stepIdx === STEP_TOTAL - 1 ? onComplete : next}
          className="px-5 py-2 rounded-lg bg-accent-teal/10 border border-accent-teal/20 text-[12px] font-mono text-accent-teal hover:bg-accent-teal/20 transition-all"
        >
          {stepIdx === STEP_TOTAL - 1 ? 'Launch Jarvis' : 'Continue →'}
        </button>
      </div>
    </motion.div>
  )
}
