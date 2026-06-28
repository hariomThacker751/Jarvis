'use client'

import { useState } from 'react'
import type { TaskData } from '@/lib/types'
import { getMonthName, isToday } from '@/lib/utils'

interface CalendarViewProps {
  taskData: TaskData | null
}

export function CalendarView({ taskData }: CalendarViewProps) {
  const [month, setMonth] = useState(new Date().getMonth())
  const [year, setYear] = useState(new Date().getFullYear())

  const today = new Date().toISOString().slice(0, 10)
  const tasks = taskData?.all_active || []
  const tasksByDate: Record<string, any[]> = {}
  tasks.forEach(t => {
    if (t.due_date) {
      (tasksByDate[t.due_date] = tasksByDate[t.due_date] || []).push(t)
    }
  })

  const firstDay = new Date(year, month, 1)
  const lastDay = new Date(year, month + 1, 0)
  let startDow = firstDay.getDay() - 1
  if (startDow < 0) startDow = 6

  const prevLast = new Date(year, month, 0).getDate()
  const dayHeaders = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

  function prevMonth() {
    if (month === 0) { setMonth(11); setYear(y => y - 1) }
    else setMonth(m => m - 1)
  }
  function nextMonth() {
    if (month === 11) { setMonth(0); setYear(y => y + 1) }
    else setMonth(m => m + 1)
  }

  const cells: { date: string; day: number; other: boolean }[] = []

  // Previous month padding
  for (let i = startDow - 1; i >= 0; i--) {
    const d = prevLast - i
    const m = month - 1 < 0 ? 11 : month - 1
    const y = month - 1 < 0 ? year - 1 : year
    cells.push({ date: `${y}-${String(m + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`, day: d, other: true })
  }

  // Current month
  for (let d = 1; d <= lastDay.getDate(); d++) {
    const ds = `${year}-${String(month + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`
    cells.push({ date: ds, day: d, other: false })
  }

  // Next month padding
  const totalCells = startDow + lastDay.getDate()
  const remaining = (7 - (totalCells % 7)) % 7
  for (let d = 1; d <= remaining; d++) {
    const m = month + 1 > 11 ? 0 : month + 1
    const y = month + 1 > 11 ? year + 1 : year
    cells.push({ date: `${y}-${String(m + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`, day: d, other: true })
  }

  return (
    <div className="card">
      <div className="card-head"><h3 className="card-title">Monthly Calendar</h3></div>
      {/* Nav */}
      <div className="flex items-center gap-3 mb-3">
        <button onClick={prevMonth} className="btn-ghost btn-sm">
          <svg viewBox="0 0 24 24" className="w-4 h-4 fill-current"><path d="M15.41 7.41L14 6l-6 6 6 6 1.41-1.41L10.83 12z"/></svg>
        </button>
        <span className="font-display font-bold text-base flex-1">{getMonthName(month)} {year}</span>
        <button onClick={nextMonth} className="btn-ghost btn-sm">
          <svg viewBox="0 0 24 24" className="w-4 h-4 fill-current"><path d="M10 6L8.59 7.41 13.17 12l-4.58 4.59L10 18l6-6z"/></svg>
        </button>
      </div>

      {/* Grid */}
      <div className="grid grid-cols-7 gap-1">
        {dayHeaders.map(d => (
          <div key={d} className="text-[10px] font-bold uppercase text-text-tertiary text-center py-2 tracking-wider">
            {d}
          </div>
        ))}
        {cells.map((cell, i) => (
          <div
            key={i}
            className={`cal-day ${cell.date === today ? 'cal-day-today' : ''} ${cell.other ? 'cal-day-other' : ''}`}
          >
            <span className={`text-[11px] font-semibold mb-0.5 ${cell.date === today ? 'text-accent-teal' : ''}`}>
              {cell.day}
            </span>
            {(tasksByDate[cell.date] || []).slice(0, 3).map((t: any) => (
              <div
                key={t.id}
                className={`cal-task ${
                  t.priority === 'high' ? 'bg-accent-coral/15 text-accent-coral' :
                  t.priority === 'medium' ? 'bg-accent-amber/15 text-accent-amber' :
                  'bg-accent-teal/15 text-accent-teal'
                }`}
              >
                {t.task}
              </div>
            ))}
            {(tasksByDate[cell.date] || []).length > 3 && (
              <span className="text-[9px] text-text-tertiary">+{tasksByDate[cell.date].length - 3} more</span>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
