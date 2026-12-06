import api from '../api/client'

// Daily check-in (engagement P1): tells the server the app was opened. The server alone decides
// which day it counts for (its own clock, in the trainer's time zone setting), so nothing here
// collects or sends dates: a day the phone was offline is simply not credited. The device's time
// zone goes along only as a first-time suggestion for a trainer who has none stored yet.
// It is silent: an error never reaches the UI and nothing here is awaited by start-up.
const legacyKeyFor = userId => `progress.checkin.pending.${userId}`

const pad = n => String(n).padStart(2, '0')
export const localDateString = (now = new Date()) =>
  `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`

// Older app versions kept a list of pending dates; it is never sent again, so drop it.
function clearLegacyPending(userId) {
  try {
    localStorage.removeItem(legacyKeyFor(userId))
  } catch {
    // storage unavailable
  }
}

const inFlight = new Set()

/** Tells the server the app was opened, when online. Resolves quietly whatever happens. */
export async function checkIn(userId, { client = api } = {}) {
  if (typeof userId !== 'number') return
  try {
    clearLegacyPending(userId)
    if (typeof navigator !== 'undefined' && navigator.onLine === false) return
    if (inFlight.has(userId)) return
    inFlight.add(userId)
    try {
      const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone
      await client.post('/progress/checkin', timeZone ? { time_zone: timeZone } : {})
    } catch {
      // best effort: the next start or return to the foreground tries again
    } finally {
      inFlight.delete(userId)
    }
  } catch {
    // never surface a check-in problem
  }
}
