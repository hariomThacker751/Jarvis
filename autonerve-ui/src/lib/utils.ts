import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function esc(str: unknown): string {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

export function timeShort(iso?: string): string {
  if (!iso) return ''
  try {
    return new Date(iso).toLocaleTimeString(undefined, {
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return iso
  }
}

export function formatDate(iso?: string): string {
  if (!iso) return ''
  try {
    return new Date(iso + 'T00:00:00').toLocaleDateString(undefined, {
      weekday: 'short',
      month: 'short',
      day: 'numeric',
    })
  } catch {
    return iso
  }
}

export function formatWeekday(iso?: string): string {
  if (!iso) return ''
  try {
    return new Date(iso + 'T00:00:00').toLocaleDateString(undefined, {
      weekday: 'long',
    })
  } catch {
    return iso
  }
}

export function isToday(iso?: string): boolean {
  if (!iso) return false
  return iso === new Date().toISOString().slice(0, 10)
}

export function todayISO(): string {
  return new Date().toISOString().slice(0, 10)
}

export function getGreeting(): string {
  const h = new Date().getHours()
  if (h < 12) return 'Good morning'
  if (h < 17) return 'Good afternoon'
  return 'Good evening'
}

export function getMonthName(m: number): string {
  return new Date(2024, m).toLocaleDateString(undefined, { month: 'long' })
}

export function pill(status: string): string {
  const map: Record<string, string> = {
    todo: 'pill-queued',
    in_progress: 'pill-running',
    done: 'pill-done',
    completed: 'pill-done',
    running: 'pill-running',
    failed: 'pill-failed',
    pending: 'pill-pending',
    pending_approval: 'pill-running',
    published: 'pill-done',
    rejected: 'pill-failed',
    queued: 'pill-queued',
    drafting: 'pill-queued',
    publishing: 'pill-running',
  }
  return map[status] || 'pill-queued'
}

export function priorityColor(p: string): string {
  const map: Record<string, string> = {
    high: 'bg-accent-coral/15 text-accent-coral',
    medium: 'bg-accent-amber/15 text-accent-amber',
    low: 'bg-accent-teal/15 text-accent-teal',
  }
  return map[p] || map.medium
}

export function statusLabel(s: string): string {
  return s.replace(/_/g, ' ')
}

// --- XP System ---
const XP_PER_LEVEL = 100

export function getLevel(xp: number): number {
  return Math.floor(xp / XP_PER_LEVEL) + 1
}

export function getLevelProgress(xp: number): number {
  return (xp % XP_PER_LEVEL) / XP_PER_LEVEL
}

export function getCurrentLevelXp(xp: number): number {
  return xp % XP_PER_LEVEL
}

// --- Confetti ---
export function fireConfetti(count = 40) {
  const colors = ['#7C5CFF', '#5BA4FF', '#3BE0C0', '#FFB84D', '#FF5C7A', '#A06BFF']
  const container = document.createElement('div')
  container.className = 'confetti-container'
  for (let i = 0; i < count; i++) {
    const p = document.createElement('div')
    p.className = 'confetti-particle'
    p.style.left = `${Math.random() * 100}%`
    p.style.top = `${Math.random() * -20}%`
    p.style.background = colors[Math.floor(Math.random() * colors.length)]
    p.style.width = `${4 + Math.random() * 6}px`
    p.style.height = `${4 + Math.random() * 8}px`
    p.style.borderRadius = Math.random() > 0.5 ? '50%' : '2px'
    p.style.animationDuration = `${1.2 + Math.random() * 1.2}s`
    p.style.animationDelay = `${Math.random() * 0.5}s`
    container.appendChild(p)
  }
  document.body.appendChild(container)
  setTimeout(() => container.remove(), 3000)
}
