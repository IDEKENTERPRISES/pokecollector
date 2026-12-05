import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'

import en from '../i18n/en'

const t = key => key.split('.').reduce((node, part) => node?.[part], en) ?? key
const state = { query: {} }

vi.mock('@tanstack/react-query', () => ({
  useQuery: () => ({ isLoading: false, isError: false, refetch: () => {}, ...state.query }),
}))
vi.mock('react-router-dom', () => ({ useParams: () => ({ userId: '2' }) }))
vi.mock('../api/client', () => ({ getUserCollection: vi.fn() }))
vi.mock('../contexts/SettingsContext', () => ({ useSettings: () => ({ t, formatPrice: String, pricePrimaryField: 'price_trend' }) }))
vi.mock('../components/TcgdexLanguageSelect', () => ({ default: () => null }))
vi.mock('../components/CardItem', () => ({ CardModal: () => null }))
vi.mock('../components/card-system', () => ({
  CardDisplay: ({ card }) => <span>{card.name}</span>,
  CardLegend: () => null,
  withCollectionItemState: card => card,
}))
vi.mock('../components/PrintingDetailBadges', () => ({ default: () => null }))
vi.mock('../hooks/useDynamicFilterUrlState', () => ({
  useDynamicFilterUrlState: () => ({ filters: { filterRarity: '', filterVariant: '', filterLang: '' } }),
}))
vi.mock('../navigation/useNavBar', () => ({ useNavBar: () => {} }))
vi.mock('./socialParts', () => ({ countLabel: () => 'count' }))

const { default: UserCollection } = await import('./UserCollection')

describe("another trainer's collection", () => {
  it('shows an error with Try again, not an empty collection', () => {
    state.query = { isError: true, data: undefined }
    const html = renderToStaticMarkup(<UserCollection />)
    expect(html).toContain('This collection could not be loaded.')
    expect(html).toContain(en.scanner.queueTryAgain)
    expect(html).not.toContain(en.collection.empty)
    expect(html).not.toContain('count')
  })

  it('keeps the cached cards when a refetch fails', () => {
    state.query = { isError: true, data: [{ id: 1, quantity: 1, card: { name: 'Pikachu' } }] }
    const html = renderToStaticMarkup(<UserCollection />)
    expect(html).toContain('Pikachu')
    expect(html).not.toContain(en.collection.userLoadFailed)
  })
})
