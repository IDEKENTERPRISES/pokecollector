import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { checkIn, localDateString } from './checkin'

vi.mock('../api/client', () => ({ default: { post: vi.fn() } }))

const key = id => `progress.checkin.pending.${id}`

const memoryStorage = () => {
  const data = new Map()
  return {
    getItem: k => (data.has(k) ? data.get(k) : null),
    setItem: (k, v) => data.set(k, String(v)),
    removeItem: k => data.delete(k),
  }
}

beforeEach(() => {
  vi.stubGlobal('localStorage', memoryStorage())
  vi.stubGlobal('navigator', { onLine: true })
})

afterEach(() => vi.unstubAllGlobals())

describe('checkIn', () => {
  it('sends only the time zone suggestion, never dates', async () => {
    const client = { post: vi.fn().mockResolvedValue({ data: {} }) }
    await checkIn(1, { client })
    expect(client.post).toHaveBeenCalledWith('/progress/checkin', {
      time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    })
  })

  it('discards dates an older app version had queued without sending them', async () => {
    localStorage.setItem(key(1), JSON.stringify(['2026-10-20', '2026-10-26']))
    const client = { post: vi.fn().mockResolvedValue({ data: {} }) }
    await checkIn(1, { client })
    expect(localStorage.getItem(key(1))).toBeNull()
    expect(JSON.stringify(client.post.mock.calls)).not.toContain('2026-10')
  })

  it('never throws when the request fails', async () => {
    const client = { post: vi.fn().mockRejectedValue(new Error('network')) }
    await expect(checkIn(1, { client })).resolves.toBeUndefined()
  })

  it('does not call while offline', async () => {
    vi.stubGlobal('navigator', { onLine: false })
    const client = { post: vi.fn() }
    await checkIn(1, { client })
    expect(client.post).not.toHaveBeenCalled()
  })

  it('ignores a missing user', async () => {
    const client = { post: vi.fn() }
    await checkIn(null, { client })
    expect(client.post).not.toHaveBeenCalled()
  })

  it('does not send the same user twice at once', async () => {
    let release
    const client = { post: vi.fn(() => new Promise(resolve => { release = resolve })) }
    const first = checkIn(1, { client })
    await checkIn(1, { client })
    expect(client.post).toHaveBeenCalledTimes(1)
    release({})
    await first
  })
})

describe('localDateString', () => {
  it('uses the local calendar day', () => {
    expect(localDateString(new Date(2026, 0, 5, 23, 59))).toBe('2026-01-05')
  })
})
