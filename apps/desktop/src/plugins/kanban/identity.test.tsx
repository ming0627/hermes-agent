// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { BoardTotals, TaskIdentity } from './identity'

const task = {
  display_id: 'BF-0001',
  id: 't_deadbeef',
  machine_id: 't_deadbeef',
  status: 'ready',
  title: 'Renderer identity probe'
}

afterEach(cleanup)

describe('desktop kanban task identity', () => {
  it.each(['card', 'drawer'] as const)('%s shows only the sequential ticket number', surface => {
    render(<TaskIdentity surface={surface} task={task} />)

    expect(screen.getByText('BF-0001')).toBeTruthy()
    expect(screen.queryByText('t_deadbeef')).toBeNull()
    expect(globalThis.document.querySelector('[title="Machine ID: t_deadbeef"]')).toBeTruthy()
  })
})

describe('desktop kanban board totals', () => {
  it('shows solved, active, and total together', () => {
    render(<BoardTotals board={{ active: 3, solved: 2, total: 5 }} />)

    expect(screen.getByText('Solved 2')).toBeTruthy()
    expect(screen.getByText('Active 3')).toBeTruthy()
    expect(screen.getByText('Total 5')).toBeTruthy()
  })
})
