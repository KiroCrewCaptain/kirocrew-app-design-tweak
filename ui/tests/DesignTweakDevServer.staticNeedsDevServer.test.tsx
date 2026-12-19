/**
 * A framework project served from disk gets the static preview's address as its
 * `previewUrl` (`previewMode: "static"`), and the framed page tells the person
 * to press Dev server in the bar. The bar must then offer that button, not the
 * disk-preview chip. A plain static folder keeps the chip.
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
  detectDevServer, setPreviewUrl, selectProject,
} from '../src/api'

const DEV_URL = 'http://127.0.0.1:5173/'
const PROXY_URL = 'http://127.0.0.1:41000/'

const VITE = {
  id: 'p1', path: '/srv/u/vite', name: 'Vite',
  previewUrl: 'http://127.0.0.1:53703/p1/', previewMode: 'static',
  needsDevServer: true, devCommand: 'npm run dev', unbundledEntry: '/src/main.tsx',
}
const PLAIN = {
  id: 'p2', path: '/srv/u/plain', name: 'Plain',
  previewUrl: 'http://127.0.0.1:53704/p2/', previewMode: 'static',
  needsDevServer: false,
}
const BARE = {
  id: 'p3', path: '/srv/u/bare', name: 'Bare', previewUrl: '', needsDevServer: true,
  devCommand: 'npm run dev',
}
const RUNNING = {
  ...VITE, previewUrl: PROXY_URL, previewMode: undefined, devUrl: DEV_URL, devRunning: true,
}

const projectsMock = fetchProjects as ReturnType<typeof vi.fn>

function serve(projects: object[], activeId: string) {
  projectsMock.mockResolvedValue({ projects, activeId, serving: true })
}

beforeEach(() => {
  localStorage.clear()
  serve([VITE, PLAIN, BARE], 'p1')
  ;(fetchQueue as ReturnType<typeof vi.fn>).mockResolvedValue({ pending: [] })
  ;(fetchHistory as ReturnType<typeof vi.fn>).mockResolvedValue({ history: [] })
  ;(fetchHealth as ReturnType<typeof vi.fn>).mockResolvedValue({ status: 'ok', dataDir: '/data' })
  ;(selectProject as ReturnType<typeof vi.fn>).mockResolvedValue({ ok: true })
  ;(setPreviewUrl as ReturnType<typeof vi.fn>).mockResolvedValue({})
  ;(detectDevServer as ReturnType<typeof vi.fn>).mockResolvedValue({ suggested: DEV_URL })
  globalThis.fetch = vi.fn(async () => new Response('', { status: 200 })) as typeof globalThis.fetch
})

const devServerButton = () => screen.findByRole('button', { name: /^dev_server$/i })
const diskChipX = () => screen.queryByRole('button', { name: /preview_from_disk_instead/i })

async function switchTo(from: string, to: string) {
  await userEvent.click(screen.getByRole('button', { name: new RegExp(from, 'i') }))
  const rows = screen.getAllByText(to)
  await userEvent.click(rows[rows.length - 1])
}

describe('preview bar for a project served from disk', () => {
  it('offers Dev server, not the disk chip, when the project needs a dev server', async () => {
    renderWithProviders(<DesignTweak />)
    expect(await devServerButton()).toBeInTheDocument()
    expect(screen.queryByText('127.0.0.1:53703/p1/')).toBeNull()
    expect(diskChipX()).toBeNull()
  })

  it('connects the running dev server when Dev server is pressed', async () => {
    renderWithProviders(<DesignTweak />)
    const button = await devServerButton()
    serve([RUNNING, PLAIN, BARE], 'p1')
    await userEvent.click(button)
    await waitFor(() => expect(setPreviewUrl).toHaveBeenCalledWith('p1', DEV_URL))
    expect(detectDevServer).toHaveBeenCalledWith('p1')
    expect(await screen.findByText('127.0.0.1:41000/')).toBeInTheDocument()
  })

  it('keeps Dev server across the next /projects response', async () => {
    const { queryClient } = renderWithProviders(<DesignTweak />)
    await devServerButton()
    const calls = projectsMock.mock.calls.length
    await queryClient.refetchQueries()
    await waitFor(() => expect(projectsMock.mock.calls.length).toBeGreaterThan(calls))
    expect(await devServerButton()).toBeInTheDocument()
    expect(diskChipX()).toBeNull()
  })

  it('keeps the disk chip for a folder whose static preview is all it needs', async () => {
    serve([VITE, PLAIN, BARE], 'p2')
    renderWithProviders(<DesignTweak />)
    expect(await screen.findByText('127.0.0.1:53704/p2/')).toBeInTheDocument()
    expect(diskChipX()).not.toBeNull()
  })

  it('shows the running dev server\'s chip once one is connected', async () => {
    serve([RUNNING, PLAIN, BARE], 'p1')
    renderWithProviders(<DesignTweak />)
    expect(await screen.findByText('127.0.0.1:41000/')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^dev_server$/i })).toBeNull()
  })

  it('offers Dev server for a project with no preview address, as before', async () => {
    serve([VITE, PLAIN, BARE], 'p3')
    renderWithProviders(<DesignTweak />)
    expect(await devServerButton()).toBeInTheDocument()
  })

  it('follows the open project when switching between the two kinds', async () => {
    renderWithProviders(<DesignTweak />)
    await devServerButton()
    await switchTo('Vite', 'Plain')
    expect(await screen.findByText('127.0.0.1:53704/p2/')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^dev_server$/i })).toBeNull()
    await switchTo('Plain', 'Vite')
    expect(await devServerButton()).toBeInTheDocument()
    expect(screen.queryByText('127.0.0.1:53704/p2/')).toBeNull()
  })
})
