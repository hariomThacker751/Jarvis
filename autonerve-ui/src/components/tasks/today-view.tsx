'use client'

import { motion } from 'framer-motion'
import type { TaskData, Task } from '@/lib/types'
import { todayISO, formatDate, priorityColor } from '@/lib/utils'
import { updateTaskStatus } from '@/lib/api'
import { toast } from 'sonner'

interface TodayViewProps {
  taskData: TaskData | null
  onRefresh: () => Promise<void>
}

function TaskCard({ task, onRefresh }: { task: Task; onRefresh: () => Promise<void> }) {
  const handleCheck = async () => {
    const newStatus = task.status === 'done' ? 'todo' : 'done'
    try {
      await updateTaskStatus(task.id, newStatus)
      await onRefresh()
      toast.success(newStatus === 'done' ? 'Task completed!' : 'Task reopened')
    } catch (err: any) {
      toast.error(err.message)
    }
  }

  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      className="bg-white/[0.04] border border-glass-stroke rounded-xl p-4 flex flex-col gap-2
                 transition-all duration-200 hover:border-glass-stroke-strong hover:shadow-lg cursor-default"
    >
      <div className="flex items-start gap-3">
        <div
          className={`tc-check ${task.status === 'done' ? 'checked' : ''}`}
          onClick={handleCheck}
        />
        <div className="flex-1 min-w-0">
          <div className={`text-sm font-semibold leading-snug ${task.status === 'done' ? 'line-through text-text-tertiary' : ''}`}>
            {task.task}
          </div>
          <div className="flex items-center gap-2 mt-1.5">
            {task.priority && (
              <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded-full uppercase tracking-wider ${priorityColor(task.priority)}`}>
                {task.priority}
              </span>
            )}
            {task.due_date && (
              <span className="text-[11px] text-text-tertiary">{formatDate(task.due_date)}</span>
            )}
          </div>
        </div>
      </div>
    </motion.div>
  )
}

export function TodayView({ taskData, onRefresh }: TodayViewProps) {
  const todayStr = todayISO()
  const all = taskData?.all_active || []
  const kanban = taskData?.kanban || { todo: [], in_progress: [], done: [] }

  const todoToday = (kanban.todo || []).filter(t =>
    t.due_date === todayStr || !t.due_date
  )
  const inProg = kanban.in_progress || []
  const doneToday = (kanban.done || []).filter(t =>
    (t.completed_at || '').startsWith(todayStr)
  )

  const total = todoToday.length + inProg.length + doneToday.length
  const pct = total ? Math.round((doneToday.length / total) * 100) : 0

  return (
    <>
      {/* Today header */}
      <div className="glass flex items-center justify-between p-6 gap-6">
        <div>
          <span className="eyebrow text-[10px] uppercase tracking-widest text-accent-teal font-semibold">Today's focus</span>
          <h2 className="font-display text-lg font-bold mt-1">
            {new Date().toLocaleDateString(undefined, {
              weekday: 'long', year: 'numeric', month: 'long', day: 'numeric',
            })}
          </h2>
        </div>
        <div className="flex flex-col items-end gap-1.5 min-w-[160px]">
          <span className="text-xs text-text-tertiary">{doneToday.length} of {total} done today</span>
          <div className="progress-bar w-[160px]">
            <div className="progress-fill" style={{ width: `${pct}%` }} />
          </div>
        </div>
      </div>

      {/* Today board */}
      <div className="grid grid-cols-3 gap-4 max-md:grid-cols-1">
        {[
          { label: 'To Do Today', tasks: todoToday, dot: 'bg-accent-blue shadow-[0_0_8px_rgba(91,164,255,0.5)]' },
          { label: 'In Progress', tasks: inProg, dot: 'bg-accent-amber shadow-[0_0_8px_rgba(255,184,77,0.5)]' },
          { label: 'Done', tasks: doneToday, dot: 'bg-accent-teal shadow-[0_0_8px_rgba(59,224,192,0.5)]' },
        ].map(col => (
          <div key={col.label} className="flex flex-col gap-2.5">
            <div className="glass flex items-center gap-2.5 px-3.5 py-2.5 rounded-xl">
              <span className={`w-2.5 h-2.5 rounded-full ${col.dot}`} />
              <h4 className="text-xs font-semibold flex-1 m-0">{col.label}</h4>
              <span className="text-[11px] font-bold text-text-tertiary bg-white/[0.06] px-2 py-0.5 rounded-full">
                {col.tasks.length}
              </span>
            </div>
            <div className="flex flex-col gap-2 min-h-[120px]">
              {col.tasks.length > 0 ? (
                col.tasks.map(t => (
                  <TaskCard key={t.id} task={t} onRefresh={onRefresh} />
                ))
              ) : (
                <p className="text-text-tertiary italic text-xs text-center py-6">
                  {col.label === 'To Do Today' ? 'Nothing due today — you\'re ahead!' :
                   col.label === 'In Progress' ? 'Pick something from To Do' :
                   'Complete tasks to see them here'}
                </p>
              )}
            </div>
          </div>
        ))}
      </div>
    </>
  )
}
