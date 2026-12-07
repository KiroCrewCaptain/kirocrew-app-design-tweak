/**
 * "Start dev server" waits for the server to listen (up to 45 s). Switching to
 * another project clears the dev-server error and the status line of the project
 * left, so a result that lands after the switch must not write them back onto
 * the project the person is now looking at.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import DesignTweak from '../src/DesignTweakPage'
import type { QueryClient } from '@tanstack/react-query'
import { renderWithProviders } from './helpers'

vi.mock('../src/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../src/api')>()),
  fetchProjects: vi.fn(),
  fetchQueue: vi.fn(),
  fetchHistory: vi.fn(),
  fetchHealth: vi.fn(),
  selectProject: vi.fn(),
  startDevServer: vi.fn(),
}))

vi.mock('../src/i18n', () => ({
  t: (key: string, vars?: Record<string, unknown>) =>
    (key.split('.').pop() ?? key) + (vars?.error ? `: ${String(vars.error)}` : ''),
}))

vi.mock('../src/delivery', () => ({
  deliveryVerdict: () => 'unknown',
  needsDeliveryRetry: () => false,
}))

import {
  fetchProjects, fetchQueue, fetchHistory, fetchHealth, selectProject, startDevServer,
} from '../src/api'

const FIRST = {
  id: 'p1', path: '/srv/u/first', name: 'First', previewUrl: '',
  needsDevServer: true, devCommand: 'npm run dev',
}
const SECOND = {
  id: 'p2', path: '/srv/u/second', name: 'Second', previewUrl: '',
  needsDevServer: true, devCommand: 'npm run dev',
}

type Settle = { resolve: (v: unknown) => void; reject: (e: Error) => void; done: Promise<unknown> }
let settle: Settle

beforeEach(() => {
  localStorage.clear()
  ;(fetchProjects as ReturnType<typeof vi.fn>).mockResolvedValue({
    projects: [FIRST, SECOND], activeId: 'p1', serving: true,
  })
  ;(fetchQueue as ReturnType<typeof vi.fn>).mockResolvedValue({ pending: [] })
  ;(fetchHistory as ReturnType<typeof vi.fn>).mockResolvedValue({ history: [] })
  ;(fetchHealth as ReturnType<typeof vi.fn>).mockResolvedValue({ status: 'ok', dataDir: '/data' })
  ;(selectProject as ReturnType<typeof vi.fn>).mockResolvedValue({ ok: true })
  // Never settles until the test says so: the slow start.
  ;(startDevServer as ReturnType<typeof vi.fn>).mockImplementation(() => {
    let resolve!: Settle['resolve']
    let reject!: Settle['reject']
    const done = new Promise((res, rej) => { resolve = res; reject = rej })
    settle = { resolve, reject, done }
    return done
  })
  globalThis.fetch = vi.fn(async () => new Response('', { status: 200 })) as typeof globalThis.fetch
})

async function startOnFirst() {
  const view = renderWithProviders(<DesignTweak />)
  await userEvent.click(await screen.findByRole('button', { name: /start_dev_server/i }))
  await waitFor(() => expect(startDevServer).toHaveBeenCalledWith('p1'))
  return view
}

async function startOnFirstThenSwitchToSecond() {
  const view = await startOnFirst()
  await userEvent.click(screen.getByRole('button', { name: /First/i }))
  await userEvent.click(screen.getByText('Second'))
  await waitFor(() => expect(selectProject).toHaveBeenCalledWith('p2'))
  return view
}

// Settles the start and waits until its handler has written what it writes.
// The handler awaited the start before this does, so it resumes first; a failure
// writes at once, a success first awaits the project refetch. The stay-on-project
// cases read the result right after this, which shows the wait is long enough.
async function finishStart(s: Settle, outcome: { ok: true } | { ok: false } | Error, queryClient: QueryClient) {
  const fetchesBefore = (fetchProjects as ReturnType<typeof vi.fn>).mock.calls.length
  await act(async () => {
    if (outcome instanceof Error) s.reject(outcome)
    else s.resolve(outcome.ok
      ? { ok: true, url: 'http://127.0.0.1:5173/', devUrl: 'http://127.0.0.1:5173/' }
      : { ok: false, error: 'port 5173 is in use' })
    await s.done.catch(() => {})
  })
  if (outcome instanceof Error || !outcome.ok) return
  await waitFor(() => expect((fetchProjects as ReturnType<typeof vi.fn>).mock.calls.length).toBeGreaterThan(fetchesBefore))
  await waitFor(() => expect(queryClient.isFetching()).toBe(0))
  await act(async () => {})
}

// The start handler's last step re-arms the Start button, so an enabled button
// is the signal that its result has been handled.
async function startHandled() {
  await waitFor(() => expect(screen.getByRole('button', { name: /start_dev_server/i })).toBeEnabled())
}

describe('a dev-server start that finishes after the person switched project', () => {
  it('does not show the first project\'s failure on the second project', async () => {
    const { queryClient } = await startOnFirstThenSwitchToSecond()
    await finishStart(settle, new Error('npm: command not found'), queryClient)
    expect(screen.queryByText(/command not found/)).toBeNull()
  })

  it('does not show the first project\'s refusal on the second project', async () => {
    const { queryClient } = await startOnFirstThenSwitchToSecond()
    await finishStart(settle, { ok: false }, queryClient)
    expect(screen.queryByText(/port 5173 is in use/)).toBeNull()
  })

  it('does not mark the second project as starting while the first one starts', async () => {
    await startOnFirstThenSwitchToSecond()
    expect(screen.getByRole('button', { name: /start_dev_server/i })).toBeEnabled()
    settle.resolve({ ok: false, error: 'x' })
    await startHandled()
  })

  it('does not announce the first project\'s running server on the second project', async () => {
    const { queryClient } = await startOnFirstThenSwitchToSecond()
    await finishStart(settle, { ok: true }, queryClient)
    expect(screen.queryByText(/dev_server_running/)).toBeNull()
  })

  it('keeps the second project reading as starting when it is started and the first one finishes', async () => {
    await startOnFirstThenSwitchToSecond()
    const firstSettle = settle
    await userEvent.click(screen.getByRole('button', { name: /start_dev_server/i }))
    await waitFor(() => expect(startDevServer).toHaveBeenCalledWith('p2'))
    firstSettle.resolve({ ok: false, error: 'x' })
    await waitFor(() => expect(screen.getByRole('button', { name: /starting/i })).toBeDisabled())
  })

  it('keeps the first project reading as starting when the person comes back while the second one starts', async () => {
    await startOnFirstThenSwitchToSecond()
    const firstSettle = settle
    await userEvent.click(screen.getByRole('button', { name: /start_dev_server/i }))
    await waitFor(() => expect(startDevServer).toHaveBeenCalledWith('p2'))
    await userEvent.click(screen.getByRole('button', { name: /Second/i }))
    await userEvent.click(screen.getByText('First'))
    await waitFor(() => expect(selectProject).toHaveBeenCalledWith('p1'))
    expect(screen.getByRole('button', { name: /starting/i })).toBeDisabled()
    firstSettle.resolve({ ok: false, error: 'x' })
    await startHandled()
  })

  it('still shows the failure when the person stays on the project it started on', async () => {
    const { queryClient } = await startOnFirst()
    await finishStart(settle, new Error('npm: command not found'), queryClient)
    expect(screen.getByText(/command not found/)).toBeInTheDocument()
  })

  it('still announces the running server when the person stays on the project it started on', async () => {
    const { queryClient } = await startOnFirst()
    await finishStart(settle, { ok: true }, queryClient)
    expect(screen.getByText(/dev_server_running/)).toBeInTheDocument()
  })
})
