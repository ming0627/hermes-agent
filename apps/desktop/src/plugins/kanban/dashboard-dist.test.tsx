// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import React from 'react'
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

interface RegisteredPlugin {
  Component: React.ComponentType
  name: string
}

const task = {
  age: { created_age_seconds: 60, started_age_seconds: null, time_to_complete_seconds: null },
  assignee: 'company-infra',
  body: 'Visible body',
  comment_count: 0,
  created_at: 1_787_000_000,
  display_id: 'BF-0001',
  id: 't_deadbeef',
  latest_summary: null,
  link_counts: { children: 0, parents: 0 },
  machine_id: 't_deadbeef',
  priority: 0,
  progress: null,
  status: 'ready',
  task_prefix: 'BF',
  task_sequence: 1,
  title: 'Renderer identity probe'
}

let registered: RegisteredPlugin | null = null

const Div = ({ children, ...props }: React.ComponentProps<'div'>) => <div {...props}>{children}</div>
const Button = ({ children, ...props }: React.ComponentProps<'button'>) => <button {...props}>{children}</button>
const Input = (props: React.ComponentProps<'input'>) => <input {...props} />
const Label = ({ children, ...props }: React.ComponentProps<'label'>) => <label {...props}>{children}</label>
const Select = ({ children, ...props }: React.ComponentProps<'select'>) => <select {...props}>{children}</select>
const SelectOption = ({ children, ...props }: React.ComponentProps<'option'>) => <option {...props}>{children}</option>
const Span = ({ children, ...props }: React.ComponentProps<'span'>) => <span {...props}>{children}</span>

const fetchJSON = vi.fn(async (url: string) => {
  if (url.includes('/config')) {
    return { include_archived_by_default: false, lane_by_profile: false, render_markdown: false }
  }

  if (url.includes('/boards')) {
    return {
      boards: [{ active: 3, name: 'BellyFed Company', slug: 'default', solved: 2, total: 5 }],
      current: 'default'
    }
  }

  if (url.includes('/tasks/t_deadbeef')) {
    return {
      attachments: [],
      child_results: [],
      comments: [],
      events: [],
      home_channels: [],
      link_display_ids: { t_parent: 'BF-0002' },
      links: { children: [], parents: ['t_parent'] },
      runs: [],
      task
    }
  }

  if (url.includes('/board')) {
    return {
      assignees: ['company-infra'],
      columns: [
        { name: 'triage', tasks: [] },
        { name: 'todo', tasks: [] },
        { name: 'ready', tasks: [task] },
        { name: 'running', tasks: [] },
        { name: 'blocked', tasks: [] },
        { name: 'review', tasks: [] },
        { name: 'done', tasks: [] }
      ],
      latest_event_id: 0,
      now: 1_787_000_100,
      tenants: []
    }
  }

  if (url.includes('/profiles')) {
    return { profiles: [] }
  }

  throw new Error(`unexpected dashboard request: ${url}`)
})

class FakeWebSocket {
  static OPEN = 1
  readyState = FakeWebSocket.OPEN
  onclose: null | (() => void) = null
  onmessage: null | (() => void) = null
  onopen: null | (() => void) = null
  close() {}
}

describe('current dashboard kanban identity renderer', () => {
  beforeAll(async () => {
    Object.assign(window, {
      __HERMES_PLUGINS__: {
        register: (name: string, Component: React.ComponentType) => {
          registered = { Component, name }
        }
      },
      __HERMES_PLUGIN_SDK__: {
        React,
        buildWsUrl: async () => 'ws://example.invalid/kanban',
        components: {
          Badge: Span,
          Button,
          Card: Div,
          CardContent: Div,
          Checkbox: Input,
          Input,
          Label,
          Select,
          SelectOption
        },
        fetchJSON,
        hooks: {
          useCallback: React.useCallback,
          useEffect: React.useEffect,
          useMemo: React.useMemo,
          useRef: React.useRef,
          useState: React.useState
        },
        useI18n: () => ({ locale: 'en', t: { kanban: null } }),
        utils: {
          cn: (...values: unknown[]) => values.filter(Boolean).join(' '),
          timeAgo: () => 'now'
        }
      }
    })
    vi.stubGlobal('WebSocket', FakeWebSocket)

    // @ts-expect-error -- the dashboard plugin is intentionally a plain-JS dist bundle.
    await import('../../../../../plugins/kanban/dashboard/dist/index.js')
  }, 30_000)

  beforeEach(() => {
    cleanup()
    localStorage.clear()
    fetchJSON.mockClear()
  })

  afterAll(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it('renders display id as the only visible ticket number with exact board totals', async () => {
    expect(registered?.name).toBe('kanban')
    const Component = registered!.Component
    render(<Component />)

    expect(await screen.findByText('BF-0001')).toBeTruthy()
    expect(screen.queryByText('t_deadbeef')).toBeNull()
    expect(globalThis.document.querySelector('[title="Machine ID: t_deadbeef"]')).toBeTruthy()
    expect(screen.getByText('Solved 2')).toBeTruthy()
    expect(screen.getByText('Active 3')).toBeTruthy()
    expect(screen.getByText('Total 5')).toBeTruthy()

    fireEvent.click(screen.getByText('Renderer identity probe'))
    await waitFor(() => expect(screen.getAllByText('BF-0001').length).toBeGreaterThanOrEqual(2))
    expect(screen.getByText('BF-0002')).toBeTruthy()
    expect(screen.queryByText('t_deadbeef')).toBeNull()
    expect(screen.queryByText('t_parent')).toBeNull()
  })
})
