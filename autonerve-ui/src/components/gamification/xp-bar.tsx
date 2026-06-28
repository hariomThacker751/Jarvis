'use client'

import { motion } from 'framer-motion'
import { useEffect, useState } from 'react'
import { Flame, Zap, Star } from 'lucide-react'
import { getTaskSummary } from '@/lib/api'

export function XPBar() {
  const [xp, setXp] = useState(0)
  const [streak, setStreak] = useState(0)
  const [level, setLevel] = useState(1)
  const [xpInLevel, setXpInLevel] = useState(0)

  useEffect(() => {
    getTaskSummary().then(s => {
      const totalXp = s.completed_today * 10 + s.streak * 5
      setXp(totalXp)
      setStreak(s.streak)
      const lvl = Math.floor(totalXp / 100) + 1
      setLevel(lvl)
      setXpInLevel(totalXp % 100)
    }).catch(() => {})
  }, [])

  return (
    <div className="glass-light px-4 py-2.5 mb-2 flex items-center gap-4 flex-wrap">
      {/* Streak */}
      <div className={`flex items-center gap-1.5 text-xs font-bold ${streak > 0 ? 'text-accent-amber' : 'text-text-tertiary'}`}>
        <Flame className={`w-3.5 h-3.5 ${streak > 0 ? 'text-accent-amber' : ''}`} />
        <span>{streak} day{streak !== 1 ? 's' : ''}</span>
      </div>

      {/* Level */}
      <div className="flex items-center gap-1.5 text-xs font-bold text-brand-300">
        <Zap className="w-3.5 h-3.5" />
        <span>Level {level}</span>
      </div>

      {/* XP Progress */}
      <div className="flex-1 min-w-[120px] max-w-[200px]">
        <div className="progress-bar">
          <motion.div
            className="progress-fill"
            initial={{ width: 0 }}
            animate={{ width: `${xpInLevel}%` }}
            transition={{ duration: 1, ease: [0.22, 1, 0.36, 1] }}
          />
        </div>
      </div>
      <span className="text-[10px] text-text-tertiary font-medium">{xpInLevel}/100 XP</span>

      {/* Total XP */}
      <div className="flex items-center gap-1 text-[10px] text-text-tertiary ml-auto">
        <Star className="w-3 h-3" />
        <span>{xp} total XP</span>
      </div>
    </div>
  )
}
