import { useEffect, useState } from 'react'
import Modal from '../ui/Modal'

/** What has to be typed before a restore may empty tables. Not translated: it is the same word everywhere. */
export const RESTORE_CONFIRM_WORD = 'DELETE'

/** The tables of a "this restore needs confirmation" answer from the server, or null. */
export function tablesNeedingConfirmation(error) {
  const detail = error?.response?.data?.detail
  return detail?.code === 'restore_needs_confirmation' && Array.isArray(detail.tables) ? detail.tables : null
}

/** The warning, the tables that would be emptied and the typed confirmation. Pure: state comes in as props. */
export function RestoreTablesForm({ tables, typed, busy, t, onTyped, onConfirm, onCancel }) {
  const ok = !busy && typed.trim() === RESTORE_CONFIRM_WORD
  const submit = event => {
    event.preventDefault()
    if (ok) onConfirm()
  }
  return (
    <form onSubmit={submit} className="space-y-4 p-5" data-testid="restore-tables-confirm">
      <p className="text-footnote font-semibold text-red-400" role="alert">{t('settings.restoreTables.warning')}</p>
      <ul className="max-h-40 overflow-y-auto rounded-lg bg-fill-tertiary px-3 py-2 text-footnote" data-testid="restore-tables-list">
        {tables.map(name => <li key={name} style={{ overflowWrap: 'anywhere' }}>{name}</li>)}
      </ul>
      <p className="text-footnote text-text-secondary">{t('settings.restoreTables.advice')}</p>
      <label className="block space-y-1">
        <span className="text-subheadline font-semibold">
          {t('settings.restoreTables.type').replace('{word}', RESTORE_CONFIRM_WORD)}
        </span>
        <input
          className="input w-full" value={typed} autoComplete="off" autoCapitalize="characters" spellCheck={false}
          data-testid="restore-tables-typed" onChange={event => onTyped(event.target.value)}
        />
      </label>
      <div className="flex gap-2">
        <button type="button" className="btn-secondary flex-1 justify-center" disabled={busy} onClick={onCancel}>{t('common.cancel')}</button>
        <button type="submit" className="btn-danger flex-1 justify-center" disabled={!ok} data-testid="restore-tables-button">
          {t('settings.restoreTables.confirm')}
        </button>
      </div>
    </form>
  )
}

/** Asks before a restore that would empty tables the backup does not contain. */
export default function RestoreTablesDialog({ tables, busy, t, onConfirm, onClose }) {
  const [typed, setTyped] = useState('')
  useEffect(() => { setTyped('') }, [tables])

  return (
    <Modal
      isOpen={Boolean(tables)}
      onClose={busy ? undefined : onClose}
      title={t('settings.restoreTables.title')}
      size="sm"
      mobileSheet={false}
      overlayClassName="z-[500]"
    >
      {tables && (
        <RestoreTablesForm
          tables={tables} typed={typed} busy={busy} t={t}
          onTyped={setTyped} onConfirm={onConfirm} onCancel={onClose}
        />
      )}
    </Modal>
  )
}
