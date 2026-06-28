'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { toast } from 'sonner'
import { useRefreshSignal } from '@/hooks/use-refresh'
import { addTask, updateTaskStatus, updateTask, deleteTask, commandTask } from '@/lib/api'
import { priorityColor } from '@/lib/utils'
import type { TaskData, Task } from '@/lib/types'

const COLUMNS = [
  { id: 'todo', label: 'To Do', color: 'border-t-accent-amber' },
  { id: 'in_progress', label: 'In Progress', color: 'border-t-accent-blue' },
  { id: 'done', label: 'Done', color: 'border-t-accent-teal' },
]

interface TaskViewProps {
  taskData: TaskData | null
  planData: any
  onRefresh: () => Promise<void>
  onPlanRefresh: () => Promise<void>
  onPlanChange: (d: any) => void
}

export function TaskView({ taskData, planData, onRefresh, onPlanRefresh, onPlanChange }: TaskViewProps) {
  const [activeView, setActiveView] = useState<'kanban' | 'timeline'>('kanban')
  const [addText, setAddText] = useState('')
  const [addPriority, setAddPriority] = useState<'high' | 'medium' | 'low'>('medium')
  const [addDue, setAddDue] = useState('')
  const [dragTarget, setDragTarget] = useState<string | null>(null)
  const [commandText, setCommandText] = useState('')
  const [showCommand, setShowCommand] = useState(false)
  const kanbanData = taskData?.kanban || { todo: [], in_progress: [], done: [] }

  const handleAdd = async () => {
    if (!addText.trim()) return
    try {
      await addTask({
        task: addText.trim(),
        priority: addPriority,
        due_date: addDue || undefined,
      })
      setAddText('')
      setAddDue('')
      toast.success('Task added')
      onRefresh()
    } catch (e: any) { toast.error(e?.message || 'Failed to add task') }
  }

  const handleStatusChange = async (id: string, status: string) => {
    try {
      await updateTaskStatus(id, status)
      onRefresh()
    } catch (e: any) { toast.error(e?.message) }
  }

  const handleDelete = async (id: string) => {
    try {
      await deleteTask(id)
      toast.success('Task deleted')
      onRefresh()
    } catch (e: any) { toast.error(e?.message) }
  }

  const handleCommand = async () => {
    if (!commandText.trim()) return
    try {
      const res = await commandTask(commandText.trim())
      toast.success(res.message || 'Command processed')
      setCommandText('')
      setShowCommand(false)
      onRefresh()
    } catch (e: any) { toast.error(e?.message || 'Command failed') }
  }

  const handleDragStart = (e: React.DragEvent, taskId: string) => {
    e.dataTransfer.setData('taskId', taskId)
  }

  const handleDragOver = (e: React.DragEvent, column: string) => {
    e.preventDefault()
    setDragTarget(column)
  }

  const handleDrop = async (e: React.DragEvent, column: string) => {
    e.preventDefault()
    setDragTarget(null)
    const taskId = e.dataTransfer.getData('taskId')
    if (taskId) {
      await handleStatusChange(taskId, column)
    }
  }

  return (
    <>
      {/* Add task bar */}
      <div className="glass p-4">
        <div className="flex gap-3 max-md:flex-col">
          <input
            className="form-input flex-1"
            placeholder="Add a task — type and press Enter..."
            value={addText}
            onChange={(e) => setAddText(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') handleAdd() }}
          />
          <select
            value={addPriority}
            onChange={(e) => setAddPriority(e.target.value as any)}
            className="form-select w-[110px]"
          >
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
          <input
            type="date"
            value={addDue}
            onChange={(e) => setAddDue(e.target.value)}
            className="form-input w-[150px]"
          />
          <button onClick={handleAdd} className="btn-primary">Add</button>
        </div>
        <div className="flex items-center gap-2 mt-2">
          <button
            onClick={() => setShowCommand(!showCommand)}
            className="text-[11px] text-text-tertiary hover:text-text-secondary px-2 py-1 rounded-lg hover:bg-white/[0.04] transition-colors"
          >
            {showCommand ? 'Hide' : 'Natural language command'}
          </button>
          <div className="flex gap-1 ml-auto">
            <button
              onClick={() => setActiveView('kanban')}
              className={`text-[11px] px-2.5 py-1 rounded-lg transition-colors ${
                activeView === 'kanban' ? 'bg-brand-soft text-white' : 'text-text-tertiary hover:text-text-secondary'
              }`}
            >
              Kanban
            </button>
            <button
              onClick={() => setActiveView('timeline')}
              className={`text-[11px] px-2.5 py-1 rounded-lg transition-colors ${
                activeView === 'timeline' ? 'bg-brand-soft text-white' : 'text-text-tertiary hover:text-text-secondary'
              }`}
            >
              Timeline
            </button>
          </div>
        </div>
        {showCommand && (
          <div className="flex gap-2 mt-2">
            <input
              className="form-input flex-1"
              placeholder="e.g. 'remind me to submit the proposal tomorrow'"
              value={commandText}
              onChange={(e) => setCommandText(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') handleCommand() }}
              autoFocus
            />
            <button onClick={handleCommand} className="btn">Process</button>
          </div>
        )}
      </div>

      {/* Kanban board */}
      {activeView === 'kanban' && (
        <div className="grid grid-cols-3 gap-3 max-md:grid-cols-1">
          {COLUMNS.map((col) => {
            const tasks = kanbanData[col.id as keyof typeof kanbanData] || []
            return (
              <div
                key={col.id}
                className={`glass p-3 border-t-2 ${col.color} transition-all duration-200 ${
                  dragTarget === col.id ? 'ring-2 ring-accent-teal/50 bg-accent-teal/[0.03]' : ''
                }`}
                onDragOver={(e) => handleDragOver(e, col.id)}
                onDragLeave={() => setDragTarget(null)}
                onDrop={(e) => handleDrop(e, col.id)}
              >
                <div className="flex items-center justify-between mb-3 px-1">
                  <h3 className="text-[12px] font-semibold uppercase tracking-wider text-text-secondary">{col.label}</h3>
                  <span className="badge badge-teal">{tasks.length}</span>
                </div>
                <div className="flex flex-col gap-2 min-h-[80px]">
                  <AnimatePresence>
                    {tasks.map((task: Task) => (
                      <motion.div
                        key={task.id}
                        layout
                        initial={{ opacity: 0, y: 8 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, scale: 0.95 }}
                        draggable
                        onDragStart={(e) => handleDragStart(e as any, task.id)}
                        className="kb-card cursor-grab active:cursor-grabbing"
                      >
                        <div className="flex items-start gap-2">
                          <button
                            onClick={() => handleStatusChange(task.id, col.id === 'done' ? 'todo' : 'done')}
                            className={`tc-check mt-0.5 ${task.status === 'done' ? 'checked' : ''}`}
                          />
                          <div className="flex-1 min-w-0">
                            <span className={`kb-text block ${task.status === 'done' ? 'line-through text-text-tertiary' : ''}`}>
                              {task.task}
                            </span>
                            <div className="flex items-center gap-2 mt-1.5">
                              <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded-full uppercase tracking-wider ${priorityColor(task.priority)}`}>
                                {task.priority}
                              </span>
                              {task.due_date && (
                                <span className="text-[10px] text-text-tertiary">
                                  {new Date(task.due_date).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}
                                </span>
                              )}
                            </div>
                          </div>
                          <button
                            onClick={() => handleDelete(task.id)}
                            className="text-text-tertiary hover:text-accent-coral text-[11px] px-1 opacity-0 hover:opacity-100 transition-opacity"
                          >
                            ✕
                          </button>
                        </div>
                      </motion.div>
                    ))}
                  </AnimatePresence>
                  {tasks.length === 0 && (
                    <div className="text-center py-6 text-text-tertiary/50 text-[12px] italic">
                      Drop tasks here
                    </div>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}

      {/* Timeline view */}
      {activeView === 'timeline' && (
        <div className="card">
          <div className="card-head">
            <h3 className="card-title">Task Timeline</h3>
          </div>
          <div className="flex flex-col gap-3">
            {taskData?.timeline?.overdue && taskData.timeline.overdue.length > 0 && (
              <div>
                <h4 className="text-[11px] font-semibold uppercase tracking-wider text-accent-coral mb-2">Overdue</h4>
                {taskData.timeline.overdue.map(t => (
                  <div key={t.id} className="flex items-center gap-3 py-2 px-3 rounded-lg hover:bg-white/[0.03] border-l-2 border-accent-coral ml-2 mb-1">
                    <span className="text-[13px] text-text-secondary flex-1 truncate">{t.task}</span>
                    <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded-full uppercase ${priorityColor(t.priority)}`}>{t.priority}</span>
                  </div>
                ))}
              </div>
            )}
            <div>
              <h4 className="text-[11px] font-semibold uppercase tracking-wider text-accent-amber mb-2">Today</h4>
              {taskData?.timeline?.today && taskData.timeline.today.length > 0 ? taskData.timeline.today.map(t => (
                <div key={t.id} className="flex items-center gap-3 py-2 px-3 rounded-lg hover:bg-white/[0.03] border-l-2 border-accent-amber ml-2 mb-1">
                  <span className="text-[13px] text-text-secondary flex-1 truncate">{t.task}</span>
                  <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded-full uppercase ${priorityColor(t.priority)}`}>{t.priority}</span>
                </div>
              )) : <p className="text-text-tertiary italic text-[12px] ml-2">Nothing due today</p>}
            </div>
            <div>
              <h4 className="text-[11px] font-semibold uppercase tracking-wider text-accent-teal mb-2">Upcoming</h4>
              {taskData?.timeline?.upcoming && taskData.timeline.upcoming.length > 0 ? taskData.timeline.upcoming.map(t => (
                <div key={t.id} className="flex items-center gap-3 py-2 px-3 rounded-lg hover:bg-white/[0.03] border-l-2 border-accent-teal ml-2 mb-1">
                  <span className="text-[13px] text-text-secondary flex-1 truncate">{t.task}</span>
                  <span className="text-[11px] text-text-tertiary flex-none">
                    {t.due_date ? new Date(t.due_date).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : ''}
                  </span>
                  <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded-full uppercase ${priorityColor(t.priority)}`}>{t.priority}</span>
                </div>
              )) : <p className="text-text-tertiary italic text-[12px] ml-2">No upcoming tasks</p>}
            </div>
          </div>
        </div>
      )}
    </>
  )
}
