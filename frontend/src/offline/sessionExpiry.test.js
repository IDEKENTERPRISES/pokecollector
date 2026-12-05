import { describe, expect, it, vi } from 'vitest'

import { clearExpiredSession, handleUnauthorized, storedUserId } from './sessionExpiry'

const memoryStorage = values => ({
  getItem: key => values[key] ?? null,
  removeItem: key => { delete values[key] },
})
const signedIn = () => ({ token: 'abc', user: JSON.stringify({ id: 7 }) })

describe('clearExpiredSession', () => {
  it('stops the writers first, then clears like a sign-out, keeping only that trainer\'s queue', async () => {
    const calls = []
    await clearExpiredSession({
      userId: 7,
      listeners: [async () => calls.push('stop')],
      clearAll: async options => calls.push(['all', options]),
      clearOthers: async options => calls.push(['others', options]),
    })
    expect(calls).toEqual(['stop', ['all', { keepOutbox: true }], ['others', { keepUserId: 7 }]])
  })

  it('drops the queue too when the trainer is unknown', async () => {
    const clearAll = vi.fn()
    const clearOthers = vi.fn()
    await clearExpiredSession({ userId: null, listeners: [], clearAll, clearOthers })
    expect(clearAll).toHaveBeenCalledWith({ keepOutbox: false })
    expect(clearOthers).not.toHaveBeenCalled()
  })

  it('never throws or waits for ever', async () => {
    const clearAll = vi.fn(() => new Promise(() => {}))
    await clearExpiredSession({ listeners: [() => { throw new Error('x') }], clearAll, timeoutMs: 10 })
    expect(clearAll).toHaveBeenCalled()
  })
})

describe('handleUnauthorized', () => {
  it('removes the sign-in at once and leaves only after the cleanup', async () => {
    const values = signedIn()
    const location = { pathname: '/wishlist', href: '/wishlist' }
    let done
    const clear = vi.fn(() => new Promise(resolve => { done = resolve }))
    const finished = handleUnauthorized({ storage: memoryStorage(values), location, clear })
    expect(values).toEqual({})
    expect(clear).toHaveBeenCalledWith({ userId: 7 })
    expect(location.href).toBe('/wishlist')
    done()
    await finished
    expect(location.href).toBe('/login')
  })

  it('does nothing more when there was no session', async () => {
    const clear = vi.fn()
    await handleUnauthorized({ storage: memoryStorage({}), location: { pathname: '/' }, clear })
    expect(clear).not.toHaveBeenCalled()
  })

  it('reloads a public page instead of leaving it', async () => {
    const location = { pathname: '/u/someone', reload: vi.fn() }
    const { isPublicSharePath } = await import('../utils/publicRoutes')
    expect(isPublicSharePath(location.pathname)).toBe(true)
    await handleUnauthorized({ storage: memoryStorage(signedIn()), location, clear: async () => {} })
    expect(location.reload).toHaveBeenCalled()
  })

  it('reads the stored trainer id safely', () => {
    expect(storedUserId(memoryStorage(signedIn()))).toBe(7)
    expect(storedUserId(memoryStorage({ user: 'not json' }))).toBeNull()
  })
})
