// Tells the server whether this device has the app open, so it does not push to a phone that is already
// looking at the app. The server decides (a push that showed nothing could make iOS drop the
// subscription), this only reports. See backend/services/push.py, `is_in_foreground`.
import { getCurrentSubscription } from './push'

export const HEARTBEAT_INTERVAL_MS = 30000
const URL = '/api/push/presence'

function authHeaders() {
  const headers = { 'Content-Type': 'application/json' }
  try {
    const token = localStorage.getItem('token')
    if (token) headers.Authorization = `Bearer ${token}`
  } catch {
    // storage blocked: the server answers 401 and nothing changes
  }
  return headers
}

// The endpoint seen last, so the "background" report needs no lookup first: iOS can suspend the page right
// after it is hidden, and anything still waiting on a promise then never runs.
let knownEndpoint = null
// Counts state changes, so a "foreground" lookup that finishes after the page was hidden sends nothing.
let latest = 0

// sendBeacon cannot carry the Authorization header, so a keepalive fetch does the report: it also survives
// the page closing.
function post(endpoint, state) {
  const request = fetch(URL, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({ endpoint, state }),
    keepalive: true,
  })
  // best effort: a missed report only means the server holds or sends a push on older information
  request?.catch?.(() => {})
}

async function lookUpAndPost(state, sequence) {
  try {
    const subscription = await getCurrentSubscription()
    knownEndpoint = subscription?.endpoint || null
    if (!knownEndpoint || sequence !== latest) return // no push on this device, or the state moved on
    post(knownEndpoint, state)
  } catch {
    // best effort
  }
}

function report(state) {
  if (typeof navigator !== 'undefined' && navigator.onLine === false) return
  latest += 1
  if (state === 'background' && knownEndpoint) {
    try {
      post(knownEndpoint, state) // sent inside the event handler, before anything is awaited
    } catch {
      // best effort
    }
    return
  }
  lookUpAndPost(state, latest)
}

// Starts reporting: "foreground" when the page is visible and every 30 s while it stays visible,
// "background" when it is hidden or going away. Returns a function that stops it.
export function startPresence(doc = document, win = window) {
  let timer = null

  const stopTimer = () => {
    if (timer !== null) {
      clearInterval(timer)
      timer = null
    }
  }
  const foreground = () => {
    report('foreground')
    if (timer === null) timer = setInterval(() => report('foreground'), HEARTBEAT_INTERVAL_MS)
  }
  const background = () => {
    stopTimer()
    report('background')
  }
  const onVisibility = () => (doc.visibilityState === 'visible' ? foreground() : background())

  doc.addEventListener('visibilitychange', onVisibility)
  win.addEventListener('pagehide', background)
  win.addEventListener('beforeunload', background)
  if (doc.visibilityState === 'visible') foreground()

  return () => {
    stopTimer()
    doc.removeEventListener('visibilitychange', onVisibility)
    win.removeEventListener('pagehide', background)
    win.removeEventListener('beforeunload', background)
  }
}
