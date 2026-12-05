/**
 * A batch the person just sent must not keep a "Send Request" retry button once
 * it has been delivered.
 *
 * The queue poll can land while the first send is still in flight: the request
 * is already sealed (state "sent", no `deliveredAt`) but the session does not
 * hold the batch yet. `verifyDelivery` then reads the transcript, finds nothing
 * and marks the request "missing". Once the send is confirmed the retry bar has
 * to go away, whether the ack lands or is lost and whether that check answers
 * before or after the send: pressing it would dispatch the same edits again.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { screen, waitFor, fireEvent, act } from '@testing-library/react'
import DesignTweak from '../src/DesignTweakPage'
import { renderWithProviders } from './helpers'
import { t as i18nT } from '../src/i18n'

vi.mock('../src/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../src/api')>()),
  fetchProjects: vi.fn(),
  fetchQueue: vi.fn(),
  fetchHistory: vi.fn(),
  fetchHealth: vi.fn(),
  sendRequest: vi.fn(),
  markDelivered: vi.fn(),
  readSlotTranscript: vi.fn(),
  createChatSlot: vi.fn(),
  sendChatMessage: vi.fn(),
  setChatSlotProject: vi.fn(),
}))

import * as api from '../src/api'
const mockFetchProjects = api.fetchProjects as ReturnType<typeof vi.fn>
const mockFetchQueue = api.fetchQueue as ReturnType<typeof vi.fn>
const mockFetchHistory = api.fetchHistory as ReturnType<typeof vi.fn>
const mockFetchHealth = api.fetchHealth as ReturnType<typeof vi.fn>
const mockSendRequest = api.sendRequest as ReturnType<typeof vi.fn>
const mockMarkDelivered = api.markDelivered as ReturnType<typeof vi.fn>
const mockReadSlotTranscript = api.readSlotTranscript as ReturnType<typeof vi.fn>
const mockCreateChatSlot = api.createChatSlot as ReturnType<typeof vi.fn>
const mockSendChatMessage = api.sendChatMessage as ReturnType<typeof vi.fn>
const mockSetChatSlotProject = api.setChatSlotProject as ReturnType<typeof vi.fn>

const PROJECT = {
  id: 'proj-1',
  path: '/srv/u/myapp',
  name: 'MyApp',
  previewUrl: 'http://127.0.0.1:5555',
}

function request(overrides: Record<string, unknown> = {}) {
  return {
    id: 'req-1',
    number: 1,
    status: 'draft',
    state: 'draft',
    projectId: 'proj-1',
    projectRoot: '/srv/u/myapp',
    comments: [
      {
        cid: 'c-1', index: 1, status: 'new', comment: 'Make the button red',
        createdAt: new Date().toISOString(), element: 'button.submit', locator: 'button.submit',
      },
    ],
    ...overrides,
  }
}

const SEALED = request({
  state: 'sent',
  status: 'sent',
  comments: [{ ...request().comments[0], status: 'sent' }],
})

const RETRY_LABEL = () => i18nT('requests.send_missing_request', { number: 1 })

beforeEach(() => {
  vi.clearAllMocks()
  vi.useFakeTimers({ shouldAdvanceTime: true })
  mockFetchProjects.mockResolvedValue({ projects: [PROJECT], activeId: 'proj-1', serving: true })
  mockFetchHealth.mockResolvedValue({ dataDir: '/srv/data/design-tweak' })
  mockFetchHistory.mockResolvedValue({ history: [] })
  mockCreateChatSlot.mockResolvedValue({ key: 'slot-key', messages: 1 })
  mockSetChatSlotProject.mockResolvedValue({ ok: true })
  mockMarkDelivered.mockResolvedValue({ ok: true })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('DesignTweak — retry bar after a send that was still in flight', () => {
  it('drops the retry button once the batch is delivered and acknowledged', async () => {
    let finishSend: () => void = () => {}
    mockFetchQueue.mockResolvedValue({ pending: [request()] })
    mockSendRequest.mockResolvedValue({ ok: true, request: SEALED })
    mockSendChatMessage.mockImplementation(
      () => new Promise<void>((resolve) => { finishSend = resolve }),
    )

    renderWithProviders(<DesignTweak />)
    fireEvent.click(await screen.findByText(i18nT('requests.send_request', { number: 1 })))
    await waitFor(() => expect(mockSendChatMessage).toHaveBeenCalled())

    // The poll lands mid-send: sealed, not yet acknowledged, not yet in the session.
    mockFetchQueue.mockResolvedValue({ pending: [SEALED] })
    mockReadSlotTranscript.mockResolvedValue({ messages: [], queue: [], hasMore: false })
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    await waitFor(() => expect(mockReadSlotTranscript).toHaveBeenCalled())
    // The request is sealed, so the draft send bar is gone: this label is the
    // retry bar, drawn while the first send is still in flight.
    expect(await screen.findByText(i18nT('requests.sending'))).toBeInTheDocument()

    // The send completes and the request is acknowledged.
    mockFetchQueue.mockResolvedValue({
      pending: [{ ...SEALED, deliveredAt: '2026-12-05T21:00:00Z' }],
    })
    await act(async () => { finishSend() })
    await waitFor(() => expect(mockMarkDelivered).toHaveBeenCalledWith('req-1'))
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })

    await waitFor(() => {
      expect(screen.queryByText(RETRY_LABEL())).not.toBeInTheDocument()
    })
  })

  it('drops the retry button after a confirmed send even when the ack is lost', async () => {
    let finishSend: () => void = () => {}
    mockFetchQueue.mockResolvedValue({ pending: [request()] })
    mockSendRequest.mockResolvedValue({ ok: true, request: SEALED })
    mockMarkDelivered.mockRejectedValue(new Error('ack lost'))
    mockSendChatMessage.mockImplementation(
      () => new Promise<void>((resolve) => { finishSend = resolve }),
    )

    renderWithProviders(<DesignTweak />)
    fireEvent.click(await screen.findByText(i18nT('requests.send_request', { number: 1 })))
    await waitFor(() => expect(mockSendChatMessage).toHaveBeenCalled())

    mockFetchQueue.mockResolvedValue({ pending: [SEALED] })
    mockReadSlotTranscript.mockResolvedValue({ messages: [], queue: [], hasMore: false })
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(await screen.findByText(i18nT('requests.sending'))).toBeInTheDocument()

    // The session accepted the batch; only the acknowledgement failed.
    await act(async () => { finishSend() })
    await waitFor(() => expect(mockMarkDelivered).toHaveBeenCalledWith('req-1'))
    await waitFor(() => {
      expect(screen.queryByText(i18nT('requests.sending'))).not.toBeInTheDocument()
    })
    expect(screen.queryByText(RETRY_LABEL())).not.toBeInTheDocument()
  })

  it('drops the retry button when the mid-send check answers after the ack', async () => {
    let finishSend: () => void = () => {}
    let answerCheck: (t: unknown) => void = () => {}
    mockFetchQueue.mockResolvedValue({ pending: [request()] })
    mockSendRequest.mockResolvedValue({ ok: true, request: SEALED })
    mockSendChatMessage.mockImplementation(
      () => new Promise<void>((resolve) => { finishSend = resolve }),
    )
    mockReadSlotTranscript.mockImplementation(
      () => new Promise((resolve) => { answerCheck = resolve }),
    )

    renderWithProviders(<DesignTweak />)
    fireEvent.click(await screen.findByText(i18nT('requests.send_request', { number: 1 })))
    await waitFor(() => expect(mockSendChatMessage).toHaveBeenCalled())

    mockFetchQueue.mockResolvedValue({ pending: [SEALED] })
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    await waitFor(() => expect(mockReadSlotTranscript).toHaveBeenCalled())

    // The send completes and is acknowledged while the check is still out.
    mockFetchQueue.mockResolvedValue({
      pending: [{ ...SEALED, deliveredAt: '2026-12-05T21:00:00Z' }],
    })
    await act(async () => { finishSend() })
    await waitFor(() => expect(mockMarkDelivered).toHaveBeenCalledWith('req-1'))
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })

    // The check read the transcript before the send landed, so it answers missing.
    await act(async () => { answerCheck({ messages: [], queue: [], hasMore: false }) })

    await waitFor(() => {
      expect(screen.queryByText(i18nT('requests.sending'))).not.toBeInTheDocument()
    })
    expect(screen.queryByText(RETRY_LABEL())).not.toBeInTheDocument()
  })

  it('drops the retry button when the mid-send check answers after a lost ack', async () => {
    let finishSend: () => void = () => {}
    let answerCheck: (t: unknown) => void = () => {}
    mockFetchQueue.mockResolvedValue({ pending: [request()] })
    mockSendRequest.mockResolvedValue({ ok: true, request: SEALED })
    mockMarkDelivered.mockRejectedValue(new Error('ack lost'))
    mockSendChatMessage.mockImplementation(
      () => new Promise<void>((resolve) => { finishSend = resolve }),
    )
    mockReadSlotTranscript.mockImplementation(
      () => new Promise((resolve) => { answerCheck = resolve }),
    )

    renderWithProviders(<DesignTweak />)
    fireEvent.click(await screen.findByText(i18nT('requests.send_request', { number: 1 })))
    await waitFor(() => expect(mockSendChatMessage).toHaveBeenCalled())

    mockFetchQueue.mockResolvedValue({ pending: [SEALED] })
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    await waitFor(() => expect(mockReadSlotTranscript).toHaveBeenCalled())

    await act(async () => { finishSend() })
    await waitFor(() => expect(mockMarkDelivered).toHaveBeenCalledWith('req-1'))
    await waitFor(() => {
      expect(screen.queryByText(i18nT('requests.sending'))).not.toBeInTheDocument()
    })

    // The check read the transcript before the send landed, so it answers missing.
    await act(async () => { answerCheck({ messages: [], queue: [], hasMore: false }) })
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })

    expect(screen.queryByText(RETRY_LABEL())).not.toBeInTheDocument()
    expect(mockSendChatMessage).toHaveBeenCalledTimes(1)
  })

  it('drops the retry button once another tab acknowledges the request', async () => {
    mockFetchQueue.mockResolvedValue({ pending: [SEALED] })
    mockReadSlotTranscript.mockResolvedValue({ messages: [], queue: [], hasMore: false })

    renderWithProviders(<DesignTweak />)
    expect(await screen.findByText(RETRY_LABEL())).toBeInTheDocument()

    mockFetchQueue.mockResolvedValue({
      pending: [{ ...SEALED, deliveredAt: '2026-12-05T21:00:00Z' }],
    })
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })

    await waitFor(() => {
      expect(screen.queryByText(RETRY_LABEL())).not.toBeInTheDocument()
    })
  })

  it('still offers the retry button for a batch the session does not hold', async () => {
    mockFetchQueue.mockResolvedValue({ pending: [SEALED] })
    mockReadSlotTranscript.mockResolvedValue({ messages: [], queue: [], hasMore: false })

    renderWithProviders(<DesignTweak />)

    expect(await screen.findByText(RETRY_LABEL())).toBeInTheDocument()
  })
})
