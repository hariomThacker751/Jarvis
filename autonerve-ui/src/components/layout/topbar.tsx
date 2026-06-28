'use client'

interface TopbarProps {
  title: string
  subtitle: string
}

export function Topbar({ title, subtitle }: TopbarProps) {
  return (
    <header className="flex items-start justify-between mb-5">
      <div>
        <h1 className="font-display text-[26px] font-bold tracking-tight m-0">{title}</h1>
        <p className="text-text-tertiary text-[13px] mt-1 m-0">{subtitle}</p>
      </div>
    </header>
  )
}
