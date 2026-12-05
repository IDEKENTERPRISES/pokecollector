// A session the server no longer accepts (401): expired, revoked, or the password changed elsewhere.
// The device is cleaned like a sign-out. The one exception is the same as the sign-out dialog's "keep":
// changes still queued for that trainer stay, are only ever sent for them, and are deleted as soon as
// anyone else signs in (clearOtherUsersData). When the trainer cannot be identified, the queue goes too.

import { clearAllUserData, clearOutboxOfOthers } from './sessionCleanup.js'
import { isPublicSharePath } from '../utils/publicRoutes.js'

const CLEANUP_TIMEOUT_MS = 4000

const expiryListeners = new Set()

/** Registers something that must stop before the data goes (cache savers, the outbox, the query cache). */
export function onSessionExpired(listener) {
  expiryListeners.add(listener)
  return () => expiryListeners.delete(listener)
}

/** The id of the signed-in trainer as stored on this device, or null. Read it before removing `user`. */
export function storedUserId(storage) {
  try {
    const id = JSON.parse((storage ?? globalThis.localStorage).getItem('user'))?.id
    return typeof id === 'number' ? id : null
  } catch {
    return null
  }
}

/** Clears the ended session's local data. Never throws, and gives up waiting after `timeoutMs`. */
export async function clearExpiredSession({
  userId = null,
  listeners = expiryListeners,
  clearAll = clearAllUserData,
  clearOthers = clearOutboxOfOthers,
  timeoutMs = CLEANUP_TIMEOUT_MS,
} = {}) {
  const run = async () => {
    for (const listener of [...listeners]) {
      try {
        await listener()
      } catch {
        // cleanup is best effort
      }
    }
    try {
      await clearAll({ keepOutbox: userId !== null })
      // With the queue kept: drop anyone else's items and the log of sent ones.
      if (userId !== null) await clearOthers({ keepUserId: userId })
    } catch {
      // the guarded steps inside already swallow their errors
    }
  }
  let timer = null
  const deadline = new Promise(resolve => { timer = setTimeout(resolve, timeoutMs) })
  await Promise.race([run(), deadline])
  clearTimeout(timer)
}

/**
 * The API client's 401 handler. The token and `user` go at once, so later 401s find no session and do
 * nothing; the page is reloaded after the cleanup, which also empties everything held in memory.
 */
export function handleUnauthorized({
  storage = globalThis.localStorage,
  location = globalThis.window?.location,
  clear = clearExpiredSession,
} = {}) {
  const token = storage.getItem('token')
  const userId = storedUserId(storage)
  storage.removeItem('token')
  storage.removeItem('user')
  if (!token) return Promise.resolve()

  // Already on the sign-in page: nothing runs for a user there, so clean without stopping or reloading.
  if (location.pathname === '/login') return clear({ userId, listeners: [] })

  const leave = () => {
    if (isPublicSharePath(location.pathname)) location.reload()
    else location.href = '/login'
  }
  return clear({ userId }).then(leave, leave)
}
