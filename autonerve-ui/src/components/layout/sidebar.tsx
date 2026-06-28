'use client'

import { useState } from 'react'

interface NavItem {
  id: string
  label: string
  icon: string
  shortcut?: string
}

const PRIMARY_NAV: NavItem[] = [
    { id: 'jarvis', label: 'Jarvis', icon: 'jarvis-core', shortcut: '⌘1' },
  { id: 'chat', label: 'AI Assistant', icon: 'M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-1 17.93c-3.95-.49-7-3.85-7-7.93 0-.62.08-1.21.21-1.79L9 15v1c0 1.1.9 2 2 2v1.93zm6.9-2.54c-.26-.81-1-1.39-1.9-1.39h-1v-3c0-.55-.45-1-1-1H8v-2h2c.55 0 1-.45 1-1V7h2c1.1 0 2-.9 2-2v-.41c2.93 1.19 5 4.06 5 7.41 0 2.08-.8 3.97-2.1 5.39z', shortcut: '⌘2' },
  { id: 'dashboard', label: 'Dashboard', icon: 'M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z', shortcut: '⌘3' },
  { id: 'plan', label: 'Plan', icon: 'M19 4h-1V2h-2v2H8V2H6v2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2zm0 16H5V10h14v10z', shortcut: '⌘4' },
  { id: 'tasks', label: 'Tasks', icon: 'M9 16.2L4.8 12l-1.4 1.4L9 19 21 7l-1.4-1.4z', shortcut: '⌘5' },
  { id: 'memory', label: 'Memory', icon: 'M12 2a7 7 0 0 0-7 7c0 2 1 3.6 2 5 .5.7 1 1.5 1 3h8c0-1.5.5-2.3 1-3 1-1.4 2-3 2-5a7 7 0 0 0-7-7z' },
]

const SECONDARY_NAV: NavItem[] = [
  { id: 'inbox', label: 'Inbox', icon: 'M19 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V5a2 2 0 0 0-2-2zm0 12h-4a3 3 0 0 1-6 0H5V5h14v10z' },
  { id: 'delegations', label: 'Delegations', icon: 'M20 6h-4V4a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v2H4a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2zM10 4h4v2h-4V4z' },
  { id: 'calendar', label: 'Calendar', icon: 'M19 4h-1V2h-2v2H8V2H6v2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2zm0 16H5V10h14v10z' },
  { id: 'browser', label: 'Browser', icon: 'M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-1 17.93c-3.95-.49-7-3.85-7-7.93 0-.62.08-1.21.21-1.79L9 15v1c0 1.1.9 2 2 2v1.93zm6.9-2.54c-.26-.81-1-1.39-1.9-1.39h-1v-3c0-.55-.45-1-1-1H8v-2h2c.55 0 1-.45 1-1V7h2c1.1 0 2-.9 2-2v-.41c2.93 1.19 5 4.06 5 7.41 0 2.08-.8 3.97-2.1 5.39z' },
  { id: 'automations', label: 'Automations', icon: 'M19.4 13a7.8 7.8 0 0 0 0-2l2-1.6-2-3.4-2.4 1a7.6 7.6 0 0 0-1.7-1l-.4-2.6H10l-.4 2.6a7.6 7.6 0 0 0-1.7 1l-2.4-1-2 3.4L3.6 11a7.8 7.8 0 0 0 0 2l-2 1.6 2 3.4 2.4-1c.5.4 1.1.7 1.7 1l.4 2.6h4l.4-2.6c.6-.3 1.2-.6 1.7-1l2.4 1 2-3.4-2-1.6zM12 15.5A3.5 3.5 0 1 1 12 8.5a3.5 3.5 0 0 1 0 7z' },
  { id: 'integrations', label: 'Integrations', icon: 'M19.4 13a7.8 7.8 0 0 0 0-2l2-1.6-2-3.4-2.4 1a7.6 7.6 0 0 0-1.7-1l-.4-2.6H10l-.4 2.6a7.6 7.6 0 0 0-1.7 1l-2.4-1-2 3.4L3.6 11a7.8 7.8 0 0 0 0 2l-2 1.6 2 3.4 2.4-1c.5.4 1.1.7 1.7 1l.4 2.6h4l.4-2.6c.6-.3 1.2-.6 1.7-1l2.4 1 2-3.4-2-1.6zM12 15.5A3.5 3.5 0 1 1 12 8.5a3.5 3.5 0 0 1 0 7z' },
  { id: 'system', label: 'System', icon: 'M12 1 3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4zm0 10.99h7c-.53 4.12-3.28 7.79-7 8.94V12H5V6.3l7-3.11v8.8z' },
]

interface SidebarProps {
  currentView: string
  onViewChange: (view: string) => void
  pendingCount: number
  connected?: boolean
  paused?: boolean
  onTogglePause?: () => void
  llmProvider?: string
}

export function Sidebar({
  currentView, onViewChange, pendingCount,
  connected, paused, onTogglePause, llmProvider,
}: SidebarProps) {
  const [collapsed, setCollapsed] = useState(false)

  return (
    <aside className={`flex flex-col gap-3 overflow-hidden h-full transition-all duration-300 ${
      collapsed ? 'w-[68px]' : 'w-[240px]'
    }`}>
      {/* Brand */}
      <div className={`flex items-center gap-3 flex-none px-3 ${collapsed ? 'justify-center' : 'px-4'} py-3`}>
        <button
          onClick={() => setCollapsed(!collapsed)}
          className="relative w-9 h-9 flex-none"
        >
          <div className="absolute inset-1 rounded-full bg-brand-gradient shadow-[0_0_18px_rgba(124,92,255,0.7)] animate-pulse-soft" />
          <div className="absolute inset-0 rounded-full border border-transparent border-t-accent-teal border-r-accent-violet animate-spin-slow" />
        </button>
        {!collapsed && (
          <div className="flex-1 min-w-0">
            <div className="font-display font-bold text-[15px] tracking-tight truncate">Autonerve</div>
            <div className="text-[10px] text-text-tertiary truncate">AI Chief of Staff</div>
          </div>
        )}
      </div>

      {/* Primary navigation */}
      <nav className="flex flex-col gap-0.5 px-2 flex-none">
        {PRIMARY_NAV.map((item) => {
          const isActive = currentView === item.id
          return (
            <button
              key={item.id}
              onClick={() => onViewChange(item.id)}
              className={`relative flex items-center gap-3 px-3 h-[40px] rounded-xl w-full text-left text-[13px] font-medium transition-all duration-200
                ${collapsed ? 'justify-center px-0' : ''}
                ${isActive
                  ? 'text-white bg-brand-soft border border-glass-stroke'
                  : 'text-text-tertiary hover:text-text-secondary hover:bg-white/[0.03] border border-transparent'}`}
              title={collapsed ? item.label : undefined}
            >
              {item.id === 'jarvis' ? (
                <svg viewBox="0 0 24 24" className="w-[18px] h-[18px] flex-none" fill="none" stroke={isActive ? '#3BE0C0' : 'currentColor'} strokeWidth="1.5" style={{ opacity: isActive ? 1 : 0.7 }}>
                  <circle cx="12" cy="12" r="9" />
                  <circle cx="12" cy="12" r="5" opacity="0.7" />
                  <circle cx="12" cy="12" r="1.5" fill={isActive ? '#3BE0C0' : 'currentColor'} stroke="none" />
                  <path d="M12 3a9 9 0 0 1 9 9" strokeLinecap="round" opacity="0.6" />
                  <circle cx="21" cy="12" r="1.5" fill={isActive ? '#3BE0C0' : 'currentColor'} stroke="none" opacity="0.8" />
                </svg>
              ) : (
                <svg viewBox="0 0 24 24" className="w-[18px] h-[18px] fill-current flex-none"
                  style={isActive ? { fill: '#3BE0C0' } : {}}>
                  <path d={item.icon} />
                </svg>
              )}
              {!collapsed && (
                <>
                  <span className="flex-1 truncate">{item.label}</span>
                  {item.shortcut && (
                    <span className="text-[10px] text-text-tertiary/50 font-mono flex-none">{item.shortcut}</span>
                  )}
                </>
              )}
              {collapsed && isActive && (
                <span className="absolute left-0 top-1/2 -translate-y-1/2 w-0.5 h-5 rounded-full bg-accent-teal" />
              )}
            </button>
          )
        })}
      </nav>

      {/* Divider */}
      <div className="border-t border-glass-stroke mx-3" />

      {/* Secondary navigation */}
      <nav className="flex flex-col gap-0.5 px-2 flex-1 overflow-y-auto scroll-area">
        {SECONDARY_NAV.map((item) => {
          const isActive = currentView === item.id
          return (
            <button
              key={item.id}
              onClick={() => onViewChange(item.id)}
              className={`relative flex items-center gap-3 px-3 h-[36px] rounded-xl w-full text-left text-[12px] font-medium transition-all duration-200
                ${collapsed ? 'justify-center px-0' : ''}
                ${isActive
                  ? 'text-white bg-brand-soft border border-glass-stroke'
                  : 'text-text-tertiary/70 hover:text-text-secondary hover:bg-white/[0.03] border border-transparent'}`}
              title={collapsed ? item.label : undefined}
            >
              <svg viewBox="0 0 24 24" className="w-[16px] h-[16px] fill-current flex-none"
                style={isActive ? { fill: '#3BE0C0' } : {}}>
                <path d={item.icon} />
              </svg>
              {!collapsed && (
                <>
                  <span className="flex-1 truncate">{item.label}</span>
                  {item.id === 'inbox' && pendingCount > 0 && (
                    <span className="badge badge-amber flex-none">{pendingCount}</span>
                  )}
                </>
              )}
            </button>
          )
        })}
      </nav>

      {/* Footer */}
      <div className="flex flex-col gap-2 flex-none px-3 pb-3">
        {!collapsed && (
          <>
            <button
              onClick={onTogglePause}
              className={`glass-soft flex items-center justify-between gap-2 px-3 py-2 text-xs w-full transition-colors
                ${paused ? 'text-accent-coral' : 'text-text-secondary hover:text-white'}`}
            >
              <span className="flex items-center gap-2">
                <span className={`w-2 h-2 rounded-full ${paused ? 'bg-accent-coral' : 'bg-accent-teal'}`} />
                {paused ? 'Paused' : 'Active'}
              </span>
              <b className="font-semibold">{paused ? 'Resume' : 'Pause'}</b>
            </button>
            <div className="flex items-center justify-between text-[10px] px-1 text-text-tertiary">
              <span className="flex items-center gap-1">
                <span className={`w-1.5 h-1.5 rounded-full ${connected ? 'bg-accent-teal' : 'bg-accent-coral'}`} />
                {connected ? 'connected' : 'offline'}
              </span>
              <span>{llmProvider || '—'}</span>
            </div>
          </>
        )}
        {collapsed && (
          <button
            onClick={onTogglePause}
            className={`w-8 h-8 rounded-full flex items-center justify-center mx-auto
              ${paused ? 'text-accent-coral' : 'text-text-secondary'}`}
            title={paused ? 'Resume' : 'Pause'}
          >
            <span className={`w-2.5 h-2.5 rounded-full ${paused ? 'bg-accent-coral' : 'bg-accent-teal'}`} />
          </button>
        )}
      </div>
    </aside>
  )
}
