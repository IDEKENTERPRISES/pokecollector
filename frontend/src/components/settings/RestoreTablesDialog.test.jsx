import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import en from '../../i18n/en'
import { RESTORE_CONFIRM_WORD, RestoreTablesForm, tablesNeedingConfirmation } from './RestoreTablesDialog'

const t = key => key.split('.').reduce((node, part) => node?.[part], en) ?? key

const form = (props = {}) => renderToStaticMarkup(createElement(RestoreTablesForm, {
  tables: ['collection', 'wishlist'], typed: '', busy: false, t,
  onTyped: vi.fn(), onConfirm: vi.fn(), onCancel: vi.fn(), ...props,
}))
const disabled = /disabled=""[^>]*data-testid="restore-tables-button"/

describe('the confirmation for a restore that empties tables', () => {
  it('names every table and warns', () => {
    const html = form()
    expect(html).toContain('<li style="overflow-wrap:anywhere">collection</li>')
    expect(html).toContain('<li style="overflow-wrap:anywhere">wishlist</li>')
    expect(html).toContain(en.settings.restoreTables.warning)
  })

  it('stays off until the word is typed exactly', () => {
    expect(form()).toMatch(disabled)
    expect(form({ typed: 'delete' })).toMatch(disabled)
    expect(form({ typed: RESTORE_CONFIRM_WORD, busy: true })).toMatch(disabled)
    expect(form({ typed: RESTORE_CONFIRM_WORD })).not.toMatch(disabled)
  })

  it('recognises only the server answer that asks for confirmation', () => {
    const asked = { response: { data: { detail: { code: 'restore_needs_confirmation', tables: ['a'] } } } }
    expect(tablesNeedingConfirmation(asked)).toEqual(['a'])
    expect(tablesNeedingConfirmation({ response: { data: { detail: 'A restore is already running' } } })).toBeNull()
    expect(tablesNeedingConfirmation(new Error('network'))).toBeNull()
  })
})
