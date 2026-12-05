import { join } from 'node:path'

import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { readSource } from './readSource'

/**
 * The injected overlay (`inject/select-to-edit.js`) runs inside the previewed
 * page, so it cannot use the dashboard's IME guard. Its two Enter-to-send
 * textareas (the new-comment composer and the follow-up reply) must still treat
 * the Enter that commits an IME candidate as the IME's key, not as "send":
 * otherwise a Japanese, Chinese or Korean comment is sent half-composed.
 *
 * Chromium reports that keydown with `isComposing: true`; WebKit fires it after
 * `compositionend` with `isComposing: false` and `keyCode: 229`.
 */
const PARENT_ORIGIN = 'http://127.0.0.1:5173'

const parent = { postMessage: vi.fn() }
let target: HTMLElement

function hostMessage(data: Record<string, unknown>): void {
  const event = new MessageEvent('message', {
    data: { source: 'kiro-ste-host', ...data },
    origin: PARENT_ORIGIN,
  })
  // jsdom only accepts a real Window as `source`; the overlay compares it to
  // `window.parent` by identity.
  Object.defineProperty(event, 'source', { value: parent })
  window.dispatchEvent(event)
}

function keydown(ta: HTMLTextAreaElement, init: KeyboardEventInit): void {
  ta.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init }))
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
  target = document.createElement('h1')
  target.id = 'title'
  document.body.appendChild(target)
  document.elementFromPoint = () => target
  const source = readSource(join(process.cwd(), '..', 'inject', 'select-to-edit.js'))
  // eslint-disable-next-line no-new-func
  new Function(source).call(window)
  hostMessage({ type: 'state', editMode: true })
})

afterEach(() => {
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
  document.querySelectorAll('textarea').forEach((node) => node.remove())
  parent.postMessage.mockClear()
})

describe('overlay composer Enter-to-send', () => {
  it('sends a finished comment on a plain Enter', () => {
    const ta = openComposer()
    ta.value = 'Make the title bigger'
    keydown(ta, { key: 'Enter' })
    const captures = sentOfType('capture')
    expect(captures).toHaveLength(1)
    expect((captures[0].payload as { comment: string }).comment).toBe('Make the title bigger')
  })

  it('does not send on Shift+Enter', () => {
    const ta = openComposer()
    ta.value = 'Make the title bigger'
    keydown(ta, { key: 'Enter', shiftKey: true })
    expect(sentOfType('capture')).toHaveLength(0)
  })

  it('does not send the Enter that commits an IME candidate (Chromium: isComposing)', () => {
    const ta = openComposer()
    ta.value = 'タイトルを大き'
    keydown(ta, { key: 'Enter', isComposing: true })
    expect(sentOfType('capture')).toHaveLength(0)
    expect(ta.value).toBe('タイトルを大き')
  })

  it('does not send the Enter that commits an IME candidate (WebKit: after compositionend)', () => {
    const ta = openComposer()
    ta.value = '标题再大一点'
    ta.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true, data: '一点' }))
    keydown(ta, { key: 'Enter', isComposing: false, keyCode: 229 })
    expect(sentOfType('capture')).toHaveLength(0)
    expect(ta.value).toBe('标题再大一点')
  })
})

describe('overlay follow-up reply Enter-to-send', () => {
  function openThreadReply(): HTMLTextAreaElement {
    hostMessage({
      type: 'requests',
      items: [
        {
          id: 'cid-1',
          number: '1.1',
          status: 'sent',
          comment: 'Make the title bigger',
          element: 'h1#title',
          locator: '#title',
          thread: [{ role: 'user', text: 'Make the title bigger' }],
        },
      ],
    })
    hostMessage({ type: 'focus', id: 'cid-1' })
    const ta = document.querySelector('textarea')
    if (!ta) throw new Error('the thread reply box did not open')
    return ta
  }

  it('sends a finished reply on a plain Enter', () => {
    const ta = openThreadReply()
    ta.value = 'and bold'
    keydown(ta, { key: 'Enter' })
    const replies = sentOfType('dispatch')
    expect(replies).toHaveLength(1)
    expect(replies[0].text).toBe('and bold')
  })

  it('does not send the Enter that commits an IME candidate (Chromium: isComposing)', () => {
    const ta = openThreadReply()
    ta.value = '太字にし'
    keydown(ta, { key: 'Enter', isComposing: true })
    expect(sentOfType('dispatch')).toHaveLength(0)
    expect(ta.value).toBe('太字にし')
  })

  it('does not send the WebKit committing keydown (isComposing false, keyCode 229)', () => {
    const ta = openThreadReply()
    ta.value = '굵게 해'
    keydown(ta, { key: 'Enter', isComposing: false, keyCode: 229 })
    expect(sentOfType('dispatch')).toHaveLength(0)
    expect(ta.value).toBe('굵게 해')
  })
})
