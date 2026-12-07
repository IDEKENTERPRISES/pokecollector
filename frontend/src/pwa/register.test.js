import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { RELOAD_LOOP_WINDOW_MS, applyUpdate, handlePreloadError } from './register'

const memoryStorage = () => {
  const values = new Map()
  return { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, String(value)), removeItem: key => values.delete(key) }
}

describe('service-worker update reloads', () => {
  let reload
  let listeners
  let store

  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-07T10:00:00Z'))
    reload = vi.fn()
    listeners = []
    store = memoryStorage()
    vi.stubGlobal('sessionStorage', store)
    vi.stubGlobal('navigator', { serviceWorker: { addEventListener: (_type, handler) => listeners.push(handler) } })
    vi.stubGlobal('window', { location: { reload } })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  const update = () => {
    const waiting = { postMessage: vi.fn() }
    expect(applyUpdate({ waiting }).applied).toBe(true)
    listeners.pop()()
  }

  it('reloads for every update in a long session, not only the first', () => {
    update()
    expect(reload).toHaveBeenCalledTimes(1)
    vi.advanceTimersByTime(RELOAD_LOOP_WINDOW_MS + 1000)
    update()
    expect(reload).toHaveBeenCalledTimes(2)
  })

  it('does not reload twice in a row for one controller change', () => {
    update()
    update()
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('reloads for a later preload error after the loop window, but not in a loop', () => {
    handlePreloadError({ preventDefault() {} })
    handlePreloadError({ preventDefault() {} })
    expect(reload).toHaveBeenCalledTimes(1)
    vi.advanceTimersByTime(RELOAD_LOOP_WINDOW_MS + 1000)
    handlePreloadError({ preventDefault() {} })
    expect(reload).toHaveBeenCalledTimes(2)
  })
})
