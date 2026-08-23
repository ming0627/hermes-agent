import type { BoardMeta, KanbanTask } from './types'

interface TaskIdentityProps {
  surface: 'card' | 'drawer'
  task: Pick<KanbanTask, 'display_id' | 'id' | 'machine_id'>
}

export function taskDisplayId(task: Pick<KanbanTask, 'display_id'>): string {
  return task.display_id || 'Unnumbered'
}

export function taskMachineId(task: Pick<KanbanTask, 'id' | 'machine_id'>): string {
  return task.machine_id || task.id
}

export function TaskIdentity({ surface, task }: TaskIdentityProps) {
  return (
    <span
      className={
        surface === 'drawer'
          ? 'font-mono text-sm font-bold tracking-[0.05em] text-foreground'
          : 'font-mono text-[0.6875rem] font-bold tracking-[0.045em] text-foreground'
      }
      data-kanban-ticket-id={taskDisplayId(task)}
      title={`Machine ID: ${taskMachineId(task)}`}
    >
      {taskDisplayId(task)}
    </span>
  )
}

export function BoardTotals({ board }: { board: Pick<BoardMeta, 'active' | 'solved' | 'total'> }) {
  const metrics = [
    ['Solved', board.solved ?? 0],
    ['Active', board.active ?? 0],
    ['Total', board.total ?? 0]
  ] as const

  return (
    <span aria-label="Board totals" className="inline-flex items-center gap-1 text-[0.625rem] tabular-nums text-(--ui-text-quaternary)">
      {metrics.map(([label, value]) => (
        <span className="rounded-full border border-(--ui-stroke-tertiary) px-1.5 py-px" key={label}>
          {label} {value}
        </span>
      ))}
    </span>
  )
}
