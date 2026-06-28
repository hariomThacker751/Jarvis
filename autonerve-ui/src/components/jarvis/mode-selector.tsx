'use client'

import { Mic, MessageSquare, Search, Zap, Code2 } from 'lucide-react'

export type JarvisMode = 'voice' | 'chat' | 'research' | 'automation' | 'coding'

interface ModeSelectorProps {
  activeMode: JarvisMode
  onModeChange: (mode: JarvisMode) => void
}

const MODES: { id: JarvisMode; label: string; icon: typeof Mic }[] = [
  { id: 'voice', label: 'Voice', icon: Mic },
  { id: 'chat', label: 'Chat', icon: MessageSquare },
  { id: 'research', label: 'Research', icon: Search },
  { id: 'automation', label: 'Automate', icon: Zap },
  { id: 'coding', label: 'Code', icon: Code2 },
]

export function ModeSelector({ activeMode, onModeChange }: ModeSelectorProps) {
  return (
    <div className="flex items-center gap-1 p-[3px] rounded-full bg-glass border border-glass-stroke backdrop-blur-xl">
      {MODES.map(({ id, label, icon: Icon }) => {
        const isActive = activeMode === id
        return (
          <button
            key={id}
            onClick={() => onModeChange(id)}
            className={`flex items-center gap-1.5 px-3 py-1.5 text-[10px] font-medium rounded-full transition-all duration-300 ${
              isActive
                ? 'bg-accent-teal/10 border border-accent-teal/25 text-accent-teal shadow-[0_0_12px_rgba(59,224,192,0.12)]'
                : 'text-text-tertiary hover:text-text-secondary border border-transparent'
            }`}
          >
            <Icon size={11} className={isActive ? 'drop-shadow-[0_0_3px_rgba(59,224,192,0.5)]' : ''} />
            <span className="hidden sm:inline">{label}</span>
          </button>
        )
      })}
    </div>
  )
}
