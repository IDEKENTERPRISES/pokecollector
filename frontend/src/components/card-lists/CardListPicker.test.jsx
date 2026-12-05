import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'

import en from '../../i18n/en'

const t = key => key.split('.').reduce((node, part) => node?.[part], en) ?? key

vi.mock('@tanstack/react-query', () => ({
  useQuery: () => ({ data: undefined, isFetching: false, isError: false, refetch: () => {} }),
}))
vi.mock('../../api/client', () => ({ searchCards: vi.fn() }))
vi.mock('../card-system', () => ({ CardDisplay: () => null, withCollectionItemState: card => card }))
vi.mock('../card-system/CardSelectionQuantityModal', () => ({ default: () => null }))
vi.mock('../CollectionCardImage', () => ({ CollectionCardDisplay: ({ card }) => <span>{card.name}</span> }))
vi.mock('../LoadError', () => ({ default: ({ message }) => <div role="alert">{message}</div> }))

const { default: CardListPicker } = await import('./CardListPicker')

const render = props => renderToStaticMarkup(<CardListPicker open title="Add" t={t} onSubmit={() => {}} {...props} />)

describe('CardListPicker when the owned cards cannot be loaded', () => {
  it('says so instead of "no cards"', () => {
    const html = render({ collection: [], collectionFailed: true })
    expect(html).toContain(en.cardListPicker.ownedLoadFailed)
    expect(html).not.toContain(en.cardListPicker.noOwnedCards)
  })

  it('shows "no cards" for a collection that really is empty', () => {
    const html = render({ collection: [] })
    expect(html).toContain(en.cardListPicker.noOwnedCards)
    expect(html).not.toContain(en.cardListPicker.ownedLoadFailed)
  })
})
