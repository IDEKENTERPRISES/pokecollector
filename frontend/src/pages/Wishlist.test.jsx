import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import en from '../i18n/en'

const t = key => key.split('.').reduce((node, part) => node?.[part], en) ?? key
const state = { query: {}, filters: {} }

vi.mock('@tanstack/react-query', () => ({
  useQuery: () => ({ isLoading: false, isError: false, refetch: () => {}, ...state.query }),
  useMutation: () => ({ mutate: () => {}, isPending: false }),
  useQueryClient: () => ({}),
}))
vi.mock('../api/client', () => ({ getWishlist: vi.fn(), removeFromWishlist: vi.fn(), updateWishlistItem: vi.fn() }))
vi.mock('../contexts/SettingsContext', () => ({
  useSettings: () => ({ t, formatPrice: eur => `£${(eur * 0.86).toFixed(2)}`, pricePrimaryField: 'price_trend', exchangeRate: 0.86, exchangeRateReady: true }),
}))
vi.mock('../contexts/ConfirmDialogContext', () => ({ useConfirmDialog: () => async () => false }))
vi.mock('../components/card-system', () => ({
  CardDialog: () => null,
  CardPriceDetails: () => null,
  CardIdentity: ({ name }) => <span>{name}</span>,
  CardRow: ({ name }) => <span>{name}</span>,
  getCardSetNumber: () => '',
}))
vi.mock('../components/collection/CollectionHeader', () => ({ default: () => null }))
vi.mock('../components/ios/Menu', () => ({ default: () => null }))
vi.mock('../components/CardItem', () => ({ CardModal: () => null }))
vi.mock('../navigation/useNavBar', () => ({ useNavBar: () => {} }))
vi.mock('../hooks/useDynamicFilterUrlState', () => ({
  useDynamicFilterUrlState: () => ({
    filters: { filterSet: '', filterRarity: '', filterMinPrice: '', filterMaxPrice: '', filterHasAlert: false, ...state.filters },
    updateFilter: () => {},
    clearFilters: () => {},
  }),
}))

const { default: Wishlist, WishlistItemEditor } = await import('./Wishlist')

const item = { id: 1, quantity: 1, price_alert_above: 11.6279, card: { name: 'Pikachu', price_trend: 10 } }

beforeEach(() => {
  state.query = {}
  state.filters = {}
})

describe('Wishlist loading failures', () => {
  it('shows an error with Try again, not an empty wishlist', () => {
    state.query = { isError: true, data: undefined }
    const html = renderToStaticMarkup(<Wishlist />)
    expect(html).toContain(en.wishlist.loadFailed)
    expect(html).toContain(en.scanner.queueTryAgain)
    expect(html).not.toContain(en.wishlist.empty)
  })

  it('keeps the cached list when a refetch fails', () => {
    state.query = { isError: true, data: [item] }
    const html = renderToStaticMarkup(<Wishlist />)
    expect(html).toContain('Pikachu')
    expect(html).not.toContain(en.wishlist.loadFailed)
  })
})

describe('Wishlist currency', () => {
  it('shows a stored EUR threshold in the display currency, in the editor too', () => {
    state.query = { data: [item] }
    expect(renderToStaticMarkup(<Wishlist />)).toContain('↑ £10.00')
    expect(renderToStaticMarkup(<WishlistItemEditor item={item} onDone={() => {}} />)).toContain('value="10.00"')
  })

  it('reads the price filters in the display currency', () => {
    state.query = { data: [item] } // €10 is £8.60
    state.filters = { filterMaxPrice: '9' }
    expect(renderToStaticMarkup(<Wishlist />)).toContain('Pikachu')
    state.filters = { filterMinPrice: '9' }
    expect(renderToStaticMarkup(<Wishlist />)).not.toContain('Pikachu')
  })
})
