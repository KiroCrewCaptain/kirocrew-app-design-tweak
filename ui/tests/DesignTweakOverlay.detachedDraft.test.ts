import { join } from 'node:path'

import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { readSource } from './readSource'

/**
 * The injected overlay (`inject/select-to-edit.js`) keeps a person's half-typed
 * comment when the page re-renders the element it is anchored to: the previewed
 * app replaces the DOM node (a list that re-keys, a widget that remounts), and
 * the composer must stay open with the text, like a failed send does
 * (`restoreFailedDraft` keeps a draft whose element left the DOM).
 */
const PARENT_ORIGIN = 'http://127.0.0.1:5173'

const parent = { postMessage: vi.fn() }
let target: HTMLElement
let frames: FrameRequestCallback[] = []

function hostMessage(data: Record<string, unknown>): void {
  const event = new MessageEvent('message', {
    data: { source: 'kiro-ste-host', ...data },
    origin: PARENT_ORIGIN,
  })
  Object.defineProperty(event, 'source', { value: parent })
  window.dispatchEvent(event)
}

/** Run the animation frames the overlay has queued, once each. */
function flushFrames(): void {
  const queued = frames
  frames = []
  queued.forEach((cb) => cb(0))
}

function sentOfType(type: string): Array<Record<string, unknown>> {
  return parent.postMessage.mock.calls
    .map((call) => call[0] as Record<string, unknown>)
    .filter((msg) => msg.source === 'kiro-select-to-edit' && msg.type === type)
}

function openComposer(): HTMLTextAreaElement {
  document.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }))
  const ta = document.querySelector('textarea')
  if (!ta) throw new Error('the composer did not open')
  return ta
}

beforeAll(() => {
  Object.defineProperty(window, 'parent', { configurable: true, value: parent })
  window.requestAnimationFrame = (cb: FrameRequestCallback) => frames.push(cb)
  window.cancelAnimationFrame = () => {}
  document.elementFromPoint = () => target
  const source = readSource(join(process.cwd(), '..', 'inject', 'select-to-edit.js'))
  // eslint-disable-next-line no-new-func
  new Function(source).call(window)
  hostMessage({ type: 'state', editMode: true })
})

afterEach(() => {
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
  document.querySelectorAll('textarea').forEach((node) => node.remove())
  target?.remove()
  frames = []
  parent.postMessage.mockClear()
  // Escape with nothing selected switches edit mode off; arm it for the next test.
  hostMessage({ type: 'state', editMode: true })
})

function mountTarget(): void {
  target = document.createElement('h1')
  target.id = 'title'
  document.body.appendChild(target)
}

describe('overlay composer when the anchored element is re-rendered away', () => {
  it('keeps the typed comment in the composer', () => {
    mountTarget()
    const ta = openComposer()
    ta.value = 'Make the title bigger and use the brand blue'
    target.remove()
    flushFrames()
    // Tracking stops once the element is gone; the composer stays put.
    expect(frames).toHaveLength(0)
    const kept = document.querySelector('textarea')
    expect(kept).not.toBeNull()
    expect(kept?.value).toBe('Make the title bigger and use the brand blue')
  })

  it('still sends the kept comment', () => {
    mountTarget()
    const ta = openComposer()
    ta.value = 'Make the title bigger'
    target.remove()
    flushFrames()
    const kept = document.querySelector('textarea')
    kept?.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }),
    )
    const captures = sentOfType('capture')
    expect(captures).toHaveLength(1)
    expect((captures[0].payload as { comment: string }).comment).toBe('Make the title bigger')
    // Ack the capture so its reply timer and pending entry do not outlive the test.
    hostMessage({ type: 'created', clientRef: captures[0].clientRef })
  })

  it('closes an empty composer for a removed element, as before', () => {
    mountTarget()
    openComposer()
    target.remove()
    flushFrames()
    expect(document.querySelector('textarea')).toBeNull()
  })

  it('closes a composer holding only spaces for a removed element', () => {
    mountTarget()
    const ta = openComposer()
    ta.value = '   '
    target.remove()
    flushFrames()
    expect(document.querySelector('textarea')).toBeNull()
  })

  it('keeps a composer on an element that is still on the page', () => {
    mountTarget()
    const ta = openComposer()
    ta.value = 'Make the title bigger'
    flushFrames()
    flushFrames()
    expect(document.querySelector('textarea')?.value).toBe('Make the title bigger')
  })
})
