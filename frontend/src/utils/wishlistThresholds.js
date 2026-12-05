// Wishlist price alerts are stored and compared in EUR (like card prices); the trainer types and reads
// them in the display currency, converted with the app's current exchange rate.
//
// Thresholds saved before this conversion are kept as they are and read as EUR, which is how the server
// has always compared them. The currency they were typed in was never recorded, so they are not migrated:
// the editor and the badge now show the value that actually fires, ready to be corrected.

import { formatMoneyInputValue, parseMoneyInputValue } from './moneyInput.js'

/** The editor's starting text for a stored EUR threshold; empty until the exchange rate is known. */
export function thresholdInputValue(storedEur, exchangeRate, exchangeRateReady = true) {
  if (!exchangeRateReady || !storedEur) return ''
  return formatMoneyInputValue(storedEur, exchangeRate)
}

/** → the update fields for the thresholds that were typed in (`null` = untouched, `''` = removed). */
export function thresholdUpdates({ above, below }, exchangeRate) {
  const updates = {}
  if (above !== null) updates.price_alert_above = parseMoneyInputValue(above, exchangeRate, null)
  if (below !== null) updates.price_alert_below = parseMoneyInputValue(below, exchangeRate, null)
  return updates
}
