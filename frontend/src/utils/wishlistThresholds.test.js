import { describe, expect, it } from 'vitest'

import { thresholdInputValue, thresholdUpdates } from './wishlistThresholds'

describe('wishlist price-alert thresholds', () => {
  it('are saved in EUR from what is typed in the display currency', () => {
    expect(thresholdUpdates({ above: '10', below: '4.30' }, 0.86)).toEqual({ price_alert_above: 11.6279, price_alert_below: 5 })
    expect(thresholdUpdates({ above: '1500', below: null }, 160)).toEqual({ price_alert_above: 9.375 })
  })

  it('are shown converted back', () => {
    expect(thresholdInputValue(11.6279, 0.86)).toBe('10.00')
    expect(thresholdInputValue(9.375, 160)).toBe('1500.00')
    expect(thresholdInputValue(12, 1)).toBe('12.00')
  })

  it('leaves untouched fields alone and removes emptied ones', () => {
    expect(thresholdUpdates({ above: null, below: null }, 0.86)).toEqual({})
    expect(thresholdUpdates({ above: '', below: null }, 0.86)).toEqual({ price_alert_above: null })
  })

  it('shows nothing without a threshold or before the rate is known', () => {
    expect(thresholdInputValue(null, 0.86)).toBe('')
    expect(thresholdInputValue(10, 1, false)).toBe('')
  })
})
