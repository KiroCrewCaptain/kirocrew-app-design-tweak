/**
 * The dev-server URL editor in the preview bar is a draft about ONE project.
 * Switching to another project must not carry the draft over: "Use" would save
 * the first project's URL as the second project's dev server.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import DesignTweak from '../src/DesignTweakPage'
import { renderWithProviders } from './helpers'

vi.mock('../src/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../src/api')>()),
  fetchProjects: vi.fn(),
  fetchQueue: vi.fn(),
  fetchHistory: vi.fn(),
  fetchHealth: vi.fn(),
  detectDevServer: vi.fn(),
  setPreviewUrl: vi.fn(),
  selectProject: vi.fn(),
  pickFolder: vi.fn(),
  addProject: vi.fn(),
}))

vi.mock('../src/i18n', () => ({
  t: (key: string) => key.split('.').pop() ?? key,
}))

vi.mock('../src/delivery', () => ({
  deliveryVerdict: () => 'unknown',
  needsDeliveryRetry: () => false,
}))

import {
  fetchProjects, fetchQueue, fetchHistory, fetchHealth,
  detectDevServer, setPreviewUrl, selectProject, pickFolder, addProject,
} from '../src/api'

const DRAFT_URL = 'http://127.0.0.1:3000/'

const FIRST = {
  id: 'p1', path: '/srv/u/first', name: 'First', previewUrl: '', needsDevServer: true,
}
const SECOND = {
  id: 'p2', path: '/srv/u/second', name: 'Second', previewUrl: 'http://127.0.0.1:5173/',
}
const THIRD = {
  id: 'p3', path: '/srv/u/third', name: 'Third', previewUrl: '',
}

beforeEach(() => {
  localStorage.clear()
  ;(fetchProjects as ReturnType<typeof vi.fn>).mockResolvedValue({
    projects: [FIRST, SECOND], activeId: 'p1', serving: true,
  })
  ;(fetchQueue as ReturnType<typeof vi.fn>).mockResolvedValue({ pending: [] })
  ;(fetchHistory as ReturnType<typeof vi.fn>).mockResolvedValue({ history: [] })
  ;(fetchHealth as ReturnType<typeof vi.fn>).mockResolvedValue({ status: 'ok', dataDir: '/data' })
  ;(selectProject as ReturnType<typeof vi.fn>).mockResolvedValue({ ok: true })
  ;(setPreviewUrl as ReturnType<typeof vi.fn>).mockResolvedValue({})
  ;(pickFolder as ReturnType<typeof vi.fn>).mockResolvedValue({ ok: true, path: THIRD.path })
  ;(addProject as ReturnType<typeof vi.fn>).mockResolvedValue({ ok: true, project: THIRD })
  ;(detectDevServer as ReturnType<typeof vi.fn>).mockResolvedValue({
    candidates: [
      { url: DRAFT_URL, port: 3000 },
      { url: 'http://127.0.0.1:4000/', port: 4000 },
    ],
  })
  globalThis.fetch = vi.fn(async () => new Response('', { status: 200 })) as typeof globalThis.fetch
})

async function openEditorOnFirst() {
  renderWithProviders(<DesignTweak />)
  await userEvent.click(await screen.findByRole('button', { name: /dev_server/i }))
  return await screen.findByDisplayValue(DRAFT_URL)
}

async function switchToSecond() {
  await userEvent.click(screen.getByRole('button', { name: /First/i }))
  await userEvent.click(screen.getByText('Second'))
  await waitFor(() => expect(selectProject).toHaveBeenCalledWith('p2'))
}

describe('dev-server URL editor across projects', () => {
  it('keeps the draft when the person picks the same project again', async () => {
    await openEditorOnFirst()
    await userEvent.click(screen.getByRole('button', { name: /First/i }))
    // The dropdown row, not the trigger: the row is the last "First" rendered.
    const rows = screen.getAllByText('First')
    await userEvent.click(rows[rows.length - 1])
    await waitFor(() => expect(selectProject).toHaveBeenCalledWith('p1'))
    expect(screen.getByDisplayValue(DRAFT_URL)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^use$/i })).toBeInTheDocument()
  })

  it('does not carry the first project\'s draft over to the project the person switches to', async () => {
    await openEditorOnFirst()
    await switchToSecond()
    expect(screen.queryByDisplayValue(DRAFT_URL)).toBeNull()
  })

  it('leaves no Use button that could save the first project\'s draft on the second', async () => {
    await openEditorOnFirst()
    await switchToSecond()
    expect(screen.queryByRole('button', { name: /^use$/i })).toBeNull()
  })

  it('closes the editor when a newly added project takes over the preview', async () => {
    await openEditorOnFirst()
    await userEvent.click(screen.getByRole('button', { name: /First/i }))
    await userEvent.click(screen.getByText('load_new_app'))
    await waitFor(() => expect(selectProject).toHaveBeenCalledWith('p3'))
    expect(screen.queryByDisplayValue(DRAFT_URL)).toBeNull()
  })
})
