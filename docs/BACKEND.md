# Backend Reference

FastAPI app entry point: `backend/main.py`.

## API Routes

### Auth

| Method | Path | Notes |
|--------|------|-------|
| POST | `/api/auth/login` | Username/password login |
| GET | `/api/auth/me` | Current authenticated user |
| GET | `/api/auth/mode` | Returns `{ multi_user: boolean }` |
| PUT | `/api/auth/mode` | Admin-only toggle for single-user vs multi-user mode |
| GET | `/api/auth/users` | Admin-only user list |
| POST | `/api/auth/users` | Admin-only user creation |
| PUT | `/api/auth/users/{user_id}` | Admin-only user update |
| DELETE | `/api/auth/users/{user_id}` | Admin-only user delete; cascades owned data cleanup |
| PUT | `/api/auth/me/password` | Change password with current password |
| PUT | `/api/auth/me/force-password` | Complete required first-login password change |
| PUT | `/api/auth/me/avatar` | Update current user's avatar |
| PUT | `/api/auth/me/username` | Update current user's profile name |
| POST | `/api/auth/invites` | Admin-only (multi-user mode): create an invite `{expires_in_days, note?}` (always a trainer invite; naming any other role is a 400); returns the invite plus its raw `token`, once (the client builds the link from its own address; the server derives no URL from `Origin` or `Referer`) |
| GET | `/api/auth/invites` | Admin-only: every invite with status (`pending`, `used`, `expired`, `revoked`), creator, who used or revoked it |
| DELETE | `/api/auth/invites/{invite_id}` | Admin-only: revoke a pending invite (an used invite answers 409) |
| GET | `/api/auth/invites/{token}/check` | Public: `{valid, reason?, role, expires_at}` and nothing else |
| POST | `/api/auth/invites/{token}/accept` | Public: `{username, password}` creates the account and signs it in like login |
| GET | `/api/auth/audit?limit&before` | Admin-only: the audit log, newest first (`{entries, next_before}`) |

#### Invites and the audit log

Code: `api/invites.py`, `services/audit.py`. Models `Invite` and `AuditLog` are new tables made by `create_all`; no migration entry is needed.

- **Invite** (`invites`): `token_hash` (SHA-256, unique; the raw token is never stored and is returned only by the create call), `created_by`, `created_at`, `expires_at`, `role` (fixed to `trainer`, kept for the audit trail), `note`, `used_at`/`used_by`, `revoked_at`/`revoked_by`. The user columns are `ON DELETE SET NULL`. Status is derived from the timestamps. Expiry is 1, 7 or 30 days (default 7).
- **Rules:** only admins invite, and only in multi-user mode (`409` otherwise; `check` answers `multi_user_off`, `accept` answers 409). An invite is single use: accepting claims it with one conditional `UPDATE`, so two simultaneous accepts cannot both succeed. The new account is always a trainer (invites never create admins, whatever an old row says), must meet the admin-creation password rules (10 to 72 bytes), a trainer name that follows the trainer name rules below, and never needs a forced password change. A validation error does not use up the invite.
- **The inviting admin is re-checked** on every `check` and `accept`: if the creator was deleted, deactivated or demoted, the pending invite answers `revoked` (and `accept` logs `invite.rejected`).
- **Trainer name rules** (`services/trainer_names.py`; invites, admin create and edit, and `PUT /api/auth/me/username`): 2 to 32 characters (an administrator may also use one), no control, invisible or look-alike compatibility characters (emoji joined with a zero-width joiner count as invisible), no repeated spaces, and unique ignoring case. A name saved before these rules stays until it is changed. Startup adds a unique index on `lower(username)`; if existing accounts differ only by case it logs them, skips the index and carries on, and adds it on the first start after they have been renamed.
- **Refusals** are `404 not_found` and `410` with `detail: {reason, message}` for `used`, `revoked` and `expired`. Bad tokens count against a per-address throttle (the login throttle's limits, a separate instance, so refused invites never lock anyone out of signing in): `429` with `Retry-After` after 10 in 5 minutes.
- **Audit log** (`audit_log`): `created_at`, `actor_user_id` (a plain id, no foreign key, so entries outlive a deleted account), `action`, `target_type`, `target_id`, `ip` (`services/client_ip.py`), `user_agent`, `details` (JSON text, never a token). Events: `invite.created`, `invite.revoked`, `invite.accepted` (with the new user id), `invite.rejected` (with the reason `not_found`, `used`, `revoked` or `expired`) and `user.created_via_invite`. To log another admin action later, call `record_audit(db, "area.action", request=request, actor=user, target_type=..., target_id=..., details={...})`.
- Tests: `tests/test_invites.py`.

### Cards

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/cards/search` | Local card search |
| GET | `/api/cards/custom` | List the current user's custom cards and shared templates |
| POST | `/api/cards/custom` | Create an owner-scoped custom card |
| POST | `/api/cards/custom/{card_id}/clone` | Copy a shared template into an independent private card |
| PUT | `/api/cards/custom/{card_id}` | Owner-only custom-card update |
| DELETE | `/api/cards/custom/{card_id}` | Owner-only custom-card delete |
| GET | `/api/cards/custom/matches` | Pending custom-card migration matches |
| POST | `/api/cards/custom/migrate/{match_id}` | Migrate custom card to API card |
| POST | `/api/cards/custom/dismiss/{match_id}` | Dismiss match |
| GET | `/api/cards/{card_id}/lang/{lang}` | Resolve equivalent card in another language |
| GET | `/api/cards/{card_id}/price-history` | Price history |
| PUT | `/api/cards/{card_id}/custom-image` | Set/clear a validated HTTPS fallback image for an API card with no TCGdex artwork (admin only; shown to everyone) |
| GET | `/api/cards/{card_id}` | Card detail |
| POST | `/api/cards/recognize` | Card recognition through the user's configured vision provider |
| POST | `/api/cards/recognize/jobs` | Sanitize and enqueue up to 50 persistent scan photos |
| GET | `/api/cards/recognize/jobs` | Current user's active/actionable scan jobs |
| GET | `/api/cards/recognize/jobs/{job_id}` | User-scoped scan job and review items, resolved items included (collapsed row) |
| GET | `/api/cards/recognize/jobs/{job_id}/items/{item_id}/image` | Private sanitized review photo |
| GET | `/api/cards/recognize/jobs/{job_id}/items/{item_id}/candidates/{index}/image` | A candidate's full-resolution artwork, served from the shared image cache |
| POST | `/api/cards/recognize/jobs/{job_id}/items/{item_id}/resolve` | Confirm/dismiss an item and delete its queued photo |
| POST | `/api/cards/recognize/jobs/{job_id}/items/{item_id}/resolve-and-add` | Atomically add the selected card and resolve the queued item |
| POST | `/api/cards/recognize/jobs/{job_id}/items/{item_id}/retry` | Retry one reviewable item individually |
| DELETE | `/api/cards/recognize/jobs/{job_id}` | Delete a job and its queued photos |

`GET /api/cards/search` accepts `q` (with `name` as a compatibility alias),
`number`, `set_id`, `type`, `category`, `subtype`, `rarity`, `artist`,
`rule_text`, `hp_min`, `hp_max`, `dex_id`, `lang`, `sort_by`, `sort_order`,
`page`, and `page_size`. Text filters are accent-insensitive. `rule_text`
searches card effects plus attack/ability names and effects. Card numbers use
the same leading-zero and alphanumeric matching as exact lookup, and `q` also
recognizes code-number pairs such as `PFL 001`.

Custom cards belong to exactly one user. Owners may publish a card as a shared template, but other users must clone it before using it in collections, wishlists, binders, products, or trades. Clones have independent IDs, metadata, images, and prices. Manual image URLs must use public HTTPS destinations and are fetched through the size-limited image proxy. During upgrade, existing custom cards become shared templates owned by the first-created admin account, while each other referencing user receives one private clone and keeps their existing references.

### Collection, Sets, Wishlist, Binders

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/collection/` | User-scoped collection |
| GET | `/api/collection/user/{user_id}` | View another user's collection (read-only, auth required) |
| POST | `/api/collection/` | Add to collection |
| POST | `/api/collection/bulk-add` | Bulk-add selected cards; commits each item independently and reports added/updated/failed counts |
| POST | `/api/collection/import-csv` | Strict CSV collection import with all-or-nothing validation |
| GET | `/api/collection/printing-detail-tags` | List reusable printing-detail tags for the current user |
| POST | `/api/collection/printing-detail-tags` | Create or reuse a normalized tag |
| PUT | `/api/collection/printing-detail-tags/{tag_id}` | Rename an owned reusable tag |
| DELETE | `/api/collection/printing-detail-tags/{tag_id}` | Delete an owned reusable tag and its associations |
| PUT | `/api/collection/{item_id}` | Update collection item |
| DELETE | `/api/collection/{item_id}` | Delete collection item |
| GET | `/api/collection/{item_id}/photo` | Read the owner's private photo for that card identity |
| POST | `/api/collection/{item_id}/photo` | Store/replace one sanitized owner photo for that card identity |
| DELETE | `/api/collection/{item_id}/photo` | Delete the owner's photo for that card identity |
| GET | `/api/collection/stats/summary` | Collection summary |
| GET | `/api/sets/` | List sets |
| GET | `/api/sets/new` | Newly detected sets |
| POST | `/api/sets/mark-seen` | Mark new-set badges seen for the current user |
| GET | `/api/sets/{set_id}` | Set detail |
| GET | `/api/sets/{set_id}/checklist` | Set checklist |
| GET | `/api/wishlist/` | Wishlist |
| POST | `/api/wishlist/` | Add wishlist item |
| PUT | `/api/wishlist/{item_id}` | Update wishlist quantity and price alerts |
| DELETE | `/api/wishlist/{item_id}` | Remove wishlist item |
| GET | `/api/binders/` | Binders |
| POST | `/api/binders/` | Create binder |
| PUT | `/api/binders/{binder_id}` | Update binder |
| POST | `/api/binders/{binder_id}/convert-to-collection` | Atomically convert a Planned Binder to a physical Binder |
| POST | `/api/binders/{binder_id}/convert-to-wishlist` | Convert a physical Binder to a Planned Binder and release allocations |
| DELETE | `/api/binders/{binder_id}` | Delete binder |
| GET | `/api/binders/{binder_id}/cards` | Binder cards |
| GET | `/api/binders/{binder_id}/optimize-prints` | Equivalent-print optimization preview |
| POST | `/api/binders/{binder_id}/optimize-prints` | Apply equivalent-print optimization |
| POST | `/api/binders/{binder_id}/cards` | Add card to binder |
| POST | `/api/binders/{binder_id}/collection-items` | Add owned collection item to binder |
| POST | `/api/binders/add-owned-set` | Create a Card List populated from an owned set |
| POST | `/api/binders/{binder_id}/add-owned-set` | Add owned cards from a set to an existing Card List |
| PUT | `/api/binders/{binder_id}/entries/{binder_card_id}` | Update binder entry quantity |
| GET | `/api/binders/{binder_id}/entries/{binder_card_id}/equivalent-prints` | List equivalent prints for an entry |
| PUT | `/api/binders/{binder_id}/entries/{binder_card_id}/card` | Switch an entry to an equivalent print |
| POST | `/api/binders/{binder_id}/entries/{binder_card_id}/wishlist` | Add the entry's needed copies to the global Wishlist |
| POST | `/api/binders/{binder_id}/wishlist` | Add all missing planned-list copies to the global Wishlist |
| GET | `/api/binders/{binder_id}/export-csv` | Binder CSV export |
| POST | `/api/binders/{binder_id}/import-csv` | Binder CSV import |
| DELETE | `/api/binders/{binder_id}/entries/{binder_card_id}` | Remove binder entry |
| DELETE | `/api/binders/{binder_id}/cards/{card_id}` | Remove card from binder |

### Decks

Decks are backed by the shared Binder/Card List tables; these compatibility
routes expose Deck-specific validation, allocation, comparison, and probability
responses.

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/decks/` | List the current user's Planned and Real Decks |
| POST | `/api/decks/` | Create a 20-, 40-, or 60-card Deck |
| GET | `/api/decks/compare` | Compare two Decks and their probability analysis |
| POST | `/api/decks/{deck_id}/duplicate` | Duplicate as a new Planned Deck without physical allocations |
| POST | `/api/decks/{deck_id}/convert-to-real` | Atomically reserve every required owned copy |
| POST | `/api/decks/{deck_id}/convert-to-planned` | Release allocations and retain the planned quantities |
| GET | `/api/decks/{deck_id}` | Deck detail with validation, composition, shortages, and allocations |
| GET | `/api/decks/{deck_id}/probability` | Opening hand/draw/prize probability analysis |
| PATCH | `/api/decks/{deck_id}` | Update Deck metadata or its individual public-sharing opt-in |
| DELETE | `/api/decks/{deck_id}` | Delete Deck and release allocations |
| POST | `/api/decks/{deck_id}/entries` | Add/increment a planned card entry |
| PATCH | `/api/decks/{deck_id}/entries/{entry_id}` | Update required quantity |
| DELETE | `/api/decks/{deck_id}/entries/{entry_id}` | Remove planned entry |

### Dashboard, Analytics, Social, Community

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/dashboard/` | Dashboard summary |
| GET | `/api/analytics/duplicates` | Duplicate cards |
| GET | `/api/analytics/top-movers` | Price movers |
| GET | `/api/analytics/rarity-stats` | Rarity distribution |
| GET | `/api/analytics/trades-summary` | Aggregate trade counts, totals, and deltas |
| GET | `/api/analytics/investment-tracker` | Portfolio history |
| GET | `/api/analytics/new-sets` | Analytics new sets |
| GET | `/api/social/leaderboard` | Multi-user leaderboard |
| GET | `/api/social/compare/{user_id}` | Multi-user comparison |
| GET | `/api/social/achievements/{user_id}` | Achievement progress; each entry also has `tier`, `track`, `art`, `unlocked_at`, `seen_at` (own user only), and the response has `tracks` (per gym-badge track: `earned`, `total`, highest `tier`). Works in single-user mode |
| GET | `/api/progress/unlocks/unseen` | Badges earned but not yet celebrated, oldest first |
| POST | `/api/progress/unlocks/seen` | Marks `{ids: [...]}` (or all, when omitted) as seen |
| GET | `/api/github/contributors` | Public GitHub contributors feed |
| GET | `/api/community/supporters` | Fresh, strictly validated public supporter registry projection; returns `503` with `Cache-Control: no-store` on any upstream or validation failure |
| GET | `/api/github/rescue-donations` | Rescue donation total from `RESCUE_DONATIONS.csv` |

### Pokédex, Profiles, and Public Sharing

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/pokedex` | Grouped or exact-form completion overview with generation/status/search/form filters |
| GET | `/api/pokedex/{entry_id}` | One species/form with ownership, related forms, and printing summary |
| GET | `/api/pokedex/images/{kind}/{entry_id}.png` | Cached `sprites` or `artwork` image, including form artwork |
| GET | `/api/profile/` | Current user's public-profile, value, and Wishlist-visibility preferences and handle |
| PUT | `/api/profile/` | Publish/unpublish profile, control values, and select Private, Trade matches, or Public Wishlist visibility |
| GET | `/api/public/profiles` | Anonymous directory of published profiles |
| GET | `/api/public/profiles/{handle}` | Anonymous published profile summary |
| GET | `/api/public/profiles/{handle}/binders/{binder_id}` | Anonymous shared collection Binder |
| GET | `/api/public/profiles/{handle}/wishlist` | Anonymous safe Wishlist projection with search, filters, sorting, and pagination |
| GET | `/api/public/profiles/{handle}/decks/{deck_id}` | Anonymous safe Planned or Real Deck projection |
| GET | `/api/public/profiles/{handle}/decks/{deck_id}/probability` | Anonymous probability analysis for a shared Deck |

### Products, Export, Backup, Sync, Settings

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/products/types` | Product type suggestions |
| GET | `/api/products/` | Product list |
| POST | `/api/products/` | Create product |
| POST | `/api/products/batch` | Create up to 200 product records in one batch |
| PUT | `/api/products/lifecycle/bulk` | Change sealed/opened state for multiple products |
| PUT | `/api/products/{product_id}` | Update product |
| DELETE | `/api/products/{product_id}` | Delete product |
| GET | `/api/products/summary` | Product summary |
| GET | `/api/products/{product_id}` | Product detail |
| POST | `/api/products/{product_id}/cards` | Link collection cards to product |
| POST | `/api/products/{product_id}/cards/bulk` | Link up to 200 collection-card selections atomically |
| DELETE | `/api/products/{product_id}/cards/{product_card_id}` | Unlink product card |
| POST | `/api/products/{product_id}/cards/{product_card_id}/sell` | Record product-card sale |
| POST | `/api/products/{product_id}/ledger` | Add product ledger entry |
| GET | `/api/trades/` | Current user's trade journal |
| GET | `/api/trades/{trade_id}` | Trade detail with immutable item snapshots |
| POST | `/api/trades/value` | Preview incoming/outgoing card values |
| POST | `/api/trades/` | Create a trade and apply inventory changes atomically |
| PUT | `/api/trades/{trade_id}` | Safely reverse and reapply an editable trade |
| GET | `/api/export/csv` | CSV export |
| GET | `/api/export/pdf` | PDF export |
| GET | `/api/backup/download` | Admin-only SQL backup |
| POST | `/api/backup/restore` | Admin-only SQL restore; starts a background job and returns 202 (409 while one runs) |
| GET | `/api/backup/restore/status` | Admin-only restore status: `{state: idle\|running\|done\|failed, started_at, finished_at, error}` |
| POST | `/api/backup/clear-image-cache` | Admin-only image cache clear |
| POST | `/api/sync/` | Admin-only full sync |
| POST | `/api/sync/prices` | Admin-only small price sync |
| POST | `/api/sync/prices/all` | Admin-only forced price sync for all tracked cards |
| POST | `/api/sync/reschedule-full` | Admin-only: change the full sync interval (1-30 days) |
| POST | `/api/sync/reschedule-prices` | Admin-only: change the price sync interval (15-1440 minutes) |
| GET | `/api/sync/status` | Sync status and history |
| GET | `/api/images/card/{card_id}/{size}` | Card image proxy/cache |
| GET | `/api/images/set/{set_id}/{image_type}` | Set `logo`/`symbol`/`series` proxy/cache; `series` serves the official series logo (see [Set series](#set-series-and-series-logos)) |
| GET | `/api/images/product/{product_id}` | Token-gated, size-limited proxy for a validated product image |
| GET | `/api/settings/` | Effective settings for current user |
| GET | `/api/settings/scanner` | Typed provider/model readiness for the current user |
| PUT | `/api/settings/scanner` | Save an already-verified scanner configuration or remove a key |
| POST | `/api/settings/scanner/test` | Two-image capability test with optional atomic save |
| GET | `/api/settings/tcgdex-languages` | Supported TCGdex language metadata |
| GET | `/api/settings/tcgdex-filter-languages` | Languages currently available for catalogue filtering |
| PUT | `/api/settings/` | Update settings |
| GET | `/api/settings/debug-log` | Admin-only debug log download |
| DELETE | `/api/settings/scan-diagnostics` | Delete all persisted scanner diagnostics for the current user |
| DELETE | `/api/settings/card-photos` | Delete all private collection-card photos for the current user |
| GET | `/api/settings/telegram_status` | Whether Telegram is configured for current user |
| GET | `/api/settings/exchange-rate` | Exchange-rate lookup for display currency |
| GET | `/api/settings/{key}` | Get one setting |
| POST | `/api/settings/{key}` | Set one setting |
| GET | `/api/health` | Unauthenticated service-health probe |

## Models

### `Card`

- Composite primary key: `{tcg_card_id}_{lang}`, for example `sv1-1_de`
- `tcg_card_id` stores the original TCGdex card id
- `set_id` stores the original TCGdex set id, not the composite set row id
- `rarity` is read-only API data
- Variant availability is represented by boolean flags:
  - `variants_normal`
  - `variants_reverse`
  - `variants_holo`
  - `variants_first_edition`

### `CollectionItem`

- Stores user-owned copies of cards
- Active fields: `card_id`, `user_id`, `quantity`, `condition`, `variant`, `purchase_price`, `lang`
- Variant values are now the physical print variants only: `Normal`, `Holo`, `Reverse Holo`, `First Edition`
- The old grading UI is gone; the database migration history still contains a legacy `grade` column, but it is not part of the current ORM model or API schema
- Existing rows are grouped by user, card, variant, language, condition,
  purchase price, and normalized printing-detail tag set when cards are added
  through the API
- `printing_detail_tags` adds reusable owner-scoped descriptors without expanding
  the fixed physical-variant enum

### `CollectionAddition`

A dated record of every card addition, in `collection_additions`. A collection row only knows its
current quantity, so copies merged into an existing row, or sold or traded later, would be missing
or misdated in the weekly recap and Wrapped. They read this table instead, as do the add-a-card
quest and big pulls. All reads and writes go through `services/collection_additions.py`, in the same
transaction as the quantity change and after `lock_user_card_allocations`.

- Columns: `user_id` (deleted with the user), `collection_item_id` (NULL once the row is gone),
  `card_id` (deleted with the card), `variant`, `lang`, `quantity` (at least 1), `added_at`
  (naive UTC), `acquired_at` (the owner's own date, nullable), `source` (`add`, `scan`, `csv`,
  `edit`, `trade`, `backfill`), `trade_id` and `trade_item_id` (plain integers, no foreign keys, so a collection-only restore never depends on trades) for cards received in a trade.
- An addition is: a manual, bulk, CSV or scanner add (new or merged row), a quantity raised in
  `PUT /collection/{id}` (the difference), and cards received in a trade or swap. Returning copies
  when a trade is edited, and merging rows when a custom card is migrated, are not additions.
- Selling, trading out or swapping away never changes the record. Deleting a row, or lowering its
  quantity by hand, takes the removed copies off that row's additions, newest first, but only
  additions made in the last 7 days. Editing a trade adjusts that trade's own additions.
- `acquired_at` set or cleared on a row applies to its additions; a later merged add starts empty.
  Variant and language changes follow. Migrating a custom card re-points the additions to the
  catalogue card before the custom card is deleted.
- Readers count a copy on `acquired_at or added_at`. `item_id` of `best_pull` and `first_card` in
  the recap and Wrapped is null when the copy has left the collection.
- Big pulls go through additions after `progress_state.last_seen_addition_id`, skip `backfill`
  rows, and record at most one event per collection row per day.
- `database.backfill_collection_additions` runs on every start (and so after restoring an older
  backup): one `backfill` addition per collection row that has none, with the row's quantity,
  `added_at` (else `acquired_at`; rows with neither are skipped) and `acquired_at`, so recap and Wrapped show the same numbers right after the upgrade.
  Past merges are not guessed. It is safe to repeat and also moves the big-pull marker past them.
- The table is wiped with the collection (`WIPE_TABLES`), deleted with an account, and part of the
  `collection` backup group.

### `CollectionCardPhoto` and `PrintingDetailTag`

- `CollectionCardPhoto` stores one private image per `user_id + card_id`; all
  grouped collection rows for that card identity share it
- Photo bytes are returned only through authenticated collection endpoints and
  never written to the globally visible catalogue-card image cache
- `PrintingDetailTag` is unique per user after Unicode normalization and a
  fixed digest key
- The same tag may be associated with collection items, product cards, product
  ledger entries, and trade items

### `Binder` / `BinderCard`

- `binder_type` is `collection`, `wishlist`, `deck`, or `physical_deck`
- Planned rows store `card_id + required_quantity`; physical rows add an exact
  `collection_item_id`
- `target_size`, when present, is 20, 40, or 60
- `is_public` applies to collection Binders and Decks exposed through public profiles
- Allocation services enforce one shared owned-copy capacity across physical
  Binders and Real Decks

### Public sharing boundary

- `User.wishlist_visibility` is constrained to `private`, `trade_matches`, or
  `public`; migrations normalize every existing row to `private`
- anonymous serializers query catalogue cards directly and exclude Wishlist
  alert state, notification history, collection ownership, physical allocation,
  purchase, condition, private-photo, and internal-row data
- private custom cards are excluded from public Wishlists and public Binders (cards, counts and values) and block Deck sharing
- every successful anonymous response requires the global feature, a live public
  owner profile, and the relevant Wishlist or Card List opt-in; responses require
  cache revalidation so revocation takes effect immediately

### Products and trades

- `ProductPurchase` tracks batch, image/Cardmarket links, notes, and lifecycle
  state (`sealed`, `opened`, `sold`, or `review`)
- `ProductCard` links opened-product contents to source collection rows while
  retaining initial, active, and sold quantities
- `ProductLedgerEntry` preserves realized sales, gains, adjustments, and trade
  outflow history even if an active collection row is later removed
- `Trade` records partner/date/notes, cash-adjusted incoming/outgoing values,
  and value delta
- `TradeItem` stores direction and a card/condition/variant/language/printing
  snapshot plus provenance used to safely edit newer trades

### `User`

- Fields include `role`, `avatar_id`, and `must_change_password`
- `must_change_password` is returned by auth responses and enforced by the frontend after login

### `Setting`

- Global key/value table
- Used for admin-only settings such as sync cadence and auth mode

### `UserSetting`

- Per-user key/value table
- Used for isolated user preferences and secrets
- Unique constraint: `user_id + key`

### Set series and series logos

`Set` carries two nullable columns for the iPhone UI's sets-by-series view:

- `series_id`: the TCGdex series ID (for example `sv`). `GET /api/sets/` returns it as `series_id`; the logo URL is never exposed.
- `series_logo`: the series' official logo URL (`<logo>.webp`, the same convention as `images_logo`).

Both are added by idempotent `ALTER TABLE sets ADD COLUMN IF NOT EXISTS` migrations. Existing installs fill them on the next full sync. During sync, `get_all_sets` already fetches `/series/{id}` for every series; it now keeps each series' `id` and `logo` on its sets (`_series_id`, `_series_logo`) and `parse_set_for_db` stores them (falling back to the embedded `serie` object). Every set-saving path skips `None` values, so a refresh without series data never clears them.

`GET /api/images/set/{set_id}/series` serves the set's series logo through the shared `ImageCache` (key `series:{lang}:{series_id}`) under the same visibility check as `logo` and `symbol`. Without a stored series logo it falls back to the namesake set's logo (same series and language, name equal to the series name), then the newest set's logo in that series. If the series has no logo in that language (TCGdex omits it for most older non-English series) and `cross_language_image_fallback` is on, it borrows the other language's series logo or the namesake/newest set's sibling logo, as the set `logo` route does. The last resort is the bundled wordmark, sent with `Cache-Control: no-store` because the service worker keeps every 200 image it sees.

### Other Core Models

- `Set`
- `WishlistItem`
- `PriceHistory`
- `PortfolioSnapshot`
- `SyncLog`
- `ImageCache`
- `CustomCardMatch`
- `ScanJob` / `ScanJobItem` / `ScanQueueUserState`
- `IdempotencyKey` (replayable `Idempotency-Key` results; see [Idempotency](#idempotency))
- `PushSubscription` (Web Push subscriptions, one row per device; see [Web push](#web-push))
- `GeminiQuotaState` / `ScannerProviderLimitState`

## Settings Scope

Current settings are split in `backend/api/settings.py`:

- `PER_USER_KEYS`
  - `language`
  - `currency`
  - `price_primary`
  - `price_display`
  - `telegram_bot_token`
  - `telegram_chat_id`
  - `telegram_enabled`
  - `price_alerts_enabled`
  - `price_alert_threshold`
  - `gemini_api_key`
  - `openai_api_key`
  - provider-specific scanner provider/model settings managed by the dedicated scanner endpoint
  - `scan_diagnostics_enabled`
  - `prefer_own_card_photos`
  - `set_overview_filters`
  - `hidden_set_ids`
  - `portfolio_display_mode`
  - provider-specific request timeouts, custom-model selections, capability
    proofs, and optional Gemini fallback preference
  - `trainer_name`
- `ADMIN_ONLY_KEYS`
  - `full_sync_interval_days`
  - `price_sync_interval_minutes`
  - `multi_user_mode`
  - `tcgdex_sync_languages`
  - `debug_mode`
  - `cross_language_price_fallback`
  - `cross_language_image_fallback`
  - `tcgdex_digital_sets_enabled`
  - `public_profiles_enabled`

Important behavior:

- Each user only reads and writes their own `UserSetting` rows
- Admin-only settings are stored globally in `settings`
- Recurring automatic syncs include a full sync cadence and a separate small price sync cadence
- `tcgdex_sync_languages` is seeded from `TCGDEX_SYNC_LANGUAGES` only when the row does not exist yet; afterward the DB value is authoritative. Empty or invalid env values safely fall back to `en,de`. The env value `all` expands to every supported TCGdex language during first bootstrap.
- Supported TCGdex sync language codes are centralized in `services/tcgdex_languages.py`. Optional extra languages are `fr`, `es`, `es-mx`, `it`, `pt`, `pt-br`, `pt-pt`, `nl`, `pl`, `ru`, `ja`, `ko`, `zh-tw`, `id`, `th`, and `zh-cn` in addition to the default `en,de`.
- English is the preferred cross-language fallback source for missing data, images, and prices by exact TCGdex ID. The backend does not guess English replacements by card name for regional-only cards.
- Admin users can receive initial fallback values from env vars for Telegram and Gemini
- `recognize.py` intentionally reads Gemini only from the current user's `UserSetting`; there is no cross-user fallback
- `scan_diagnostics_enabled` is off by default and is effective only when the server configures `SCAN_TRACE_DIR`

## Sync & Backup Behavior

### Sync

- `/api/sync/`, `/api/sync/prices`, `/api/sync/prices/all`, and the two `/api/sync/reschedule-*` routes enforce admin access
- Sync intervals outside the allowed range are refused (`services/sync_intervals.py`); a stored value outside it is corrected when the scheduler starts
- `/api/sync/` runs the full TCGdex set/card sync using the configured `tcgdex_sync_languages`
- `/api/sync/prices` runs the small tracked-card price sync
- `/api/sync/prices/all` force-refreshes prices for all tracked cards
- Sync status returns current flags plus the last 10 sync log rows
- Sync status also returns `progress` while a sync runs: `{kind, stage, done, total}` (`kind` is `full` or `price`; `stage` is `sets`, `cards`, `metadata`, `prices` or `retrying`; `total` 0 means the size is not known yet), else `null`. It lives in memory (`services/sync_progress.py`), with no database write per card. Each sync log row (`last_sync`, `history`) carries `retry`: `{retried, recovered, still_failing, permanent}` or `null`.
- Transient TCGdex failures (5xx, 429, timeouts, connection errors) are not dropped: the sync queues the failed set-detail, set card list, card metadata and price lookups (`services/sync_retry.py`) and retries them at the end, up to 3 rounds with exponential backoff (2 s, 4 s, 8 s) that honours `Retry-After` (capped at 60 s). A transient metadata failure gives its claim back, so it does not start the 7-day `last_metadata_enrichment_attempt_at` cooldown; a 404 or other 4xx keeps today's behaviour. Lookups that still fail are counted in `still_failing` and tried again by the next sync. Each round logs one summary line, and the counts are stored in `sync_log.retry_summary` (JSON text).
- Full sync and price sync can be rescheduled through dedicated endpoints

### Selective Backup

`GET /api/backup/download` accepts `include` as a comma-separated query param.

Supported groups:

- `full`
- `collection`
- `users`
- `cards`
- `products`
- `system`
- `images`

Current table mapping:

- `collection`: `collection`, `collection_additions`, `wishlist`, `binders`, `binder_cards`,
  `printing_detail_tags`, `collection_printing_detail_tags`
- `users`: `users`, `user_settings`, `settings`, `printing_detail_tags`
- `cards`: `cards`, `sets`, `price_history`, `custom_card_matches`
- `products`: `product_purchases`, `product_cards`, `product_ledger_entries`,
  `portfolio_snapshots`, `printing_detail_tags`,
  `product_card_printing_detail_tags`, `product_ledger_printing_detail_tags`
- `system`: `sync_log`
- `images`: `image_cache`

If `include=full`, image cache is excluded unless `images` is also explicitly included.

Use `full` for disaster recovery. Selective mappings are targeted export groups,
not guaranteed standalone restore sets: they may depend on rows in another
group and currently do not include every independent newer table, including
trades, trade-item tag associations, private collection-card photos, and scan
queue/provider state. A full dump includes those database tables. Scanner trace
and queued-photo files remain filesystem data and are not part of SQL backups.

### Wipe all user data

`GET /api/admin/data-wipe/preview` (admin) returns the row counts that would be
deleted, the kept tables, readiness (`ADMIN_USERNAME` and `ADMIN_PASSWORD` set)
and any busy reason. `POST /api/admin/data-wipe` runs it (body `phrase` =
`WIPE ALL DATA`, `password` when logins are enforced). Scan traces and
`card-match` are never deleted; `services/trace_photos.py` first copies each
trace's review photo beside it. The table
classification lives in `services/data_wipe.py` (`WIPE_TABLES` / `KEEP_TABLES`);
`tests/test_data_wipe.py` fails when a table is in neither or both. See
"Wiping user data" in `docs/DEPLOYMENT.md`. `GET /api/health` also returns
`data_epoch` (a `settings` row, created on first use and replaced by every wipe).

### Server backups

`GET /api/backup/server` lists the `.sql` files in the backups folder (admin only),
`GET /api/backup/server/download?filename=` streams one and
`POST /api/backup/server/restore` (`{filename, password, confirm_tables}`) starts the normal
restore job from a copy of it (same guard, timeout, status and lock). File names
are bare names only (`^[A-Za-z0-9][A-Za-z0-9._-]*\.sql$`, no `..`, no symlinks,
regular file directly in the folder). Download and restore write `backup.download`
and `backup.restore` audit entries. See "Server backups" in `docs/DEPLOYMENT.md`.

### Manual restore

`POST /api/backup/restore` accepts only a non-empty `.sql` upload, streams it to
a temporary file, checks it, and starts `psql` (`ON_ERROR_STOP=1`, `--no-psqlrc`,
`--single-transaction`) in a background thread, answering 202 at once. The job
is limited by `RESTORE_TIMEOUT_SECONDS` (default 3600); on timeout `psql` is
killed and PostgreSQL rolls the transaction back. `GET /api/backup/restore/status`
reports the state, kept in memory and in `restore_status.json` under the backup
directory; while a restore runs it authenticates the starting admin from the
signed token alone, because the restore holds locks on `users`. Any SQL error
rolls back the whole restore. The
temporary file is removed whether the operation succeeds or fails. After a
successful restore the endpoint also deletes every row in `idempotency_keys`
(best effort): an older dump would otherwise leave keys whose business rows no
longer exist, and replaying one would silently drop the add. After a manual
`psql` restore run `DELETE FROM idempotency_keys;`. The table is not part of
the selective backup groups but is included in full dumps.

Before the job starts, `services/restore_sql_guard.py` accepts only the
statements and function calls a `pg_dump` of this schema contains (a new schema
feature, such as a function in a column default, must be added there), and
`services/restore_schema.py` works out which live tables the restore would leave
empty. If there are any, the endpoint answers 409
(`detail.code = restore_needs_confirmation`, `detail.tables`) until the request
names them in `confirm_tables` (comma separated in the upload form, a list in the
server restore). The job then writes `pre-restore-<UTC>.sql` (aborting if it
cannot; `PRE_RESTORE_BACKUP_KEEP`, default 5), blanks `OWNER TO` lines, and
deletes `user_sessions` inside the restore transaction. The status adds
`safety_backup` (the file name), and its starter can still read it for ten
minutes after the job ends. All dumps are made with `--no-owner --no-privileges`.

### Automatic Pre-upgrade Backup

The backend image installs PostgreSQL 18 client tools so `pg_dump` can back up the default PostgreSQL 18 service and newer external PostgreSQL 18 servers. PostgreSQL requires `pg_dump` to be at least as new as the server major version.

`backend/services/pre_upgrade_backup.py` runs before `init_db()` startup migrations.

Behavior:

- Reads the current app version from `VERSION` through `backend/main.py`.
- Reads `settings.last_successful_app_version` from the existing database.
- Skips fresh installs where the `settings` table does not exist yet.
- Creates a full SQL dump in `/app/backups` when an existing install starts on a new version.
- Uses filenames like `pre_upgrade_1.17.0_to_1.18.0_20260526_010500.sql`.
- Records `last_successful_app_version` only after startup initialization succeeds.
- Retains the newest `PRE_UPGRADE_BACKUP_KEEP` automatic backups, default `10`, minimum `1`.
- Writes dumps to a temporary filename first, then atomically renames after a successful non-empty `pg_dump` so partial files are not treated as valid backups.

Environment controls:

- `PRE_UPGRADE_BACKUP_ENABLED`, default `true`
- `PRE_UPGRADE_BACKUP_REQUIRED`, default `true`; when true, startup fails before migrations if `pg_dump` fails
- `PRE_UPGRADE_BACKUP_KEEP`, default `10`, minimum `1`

## Scanner Notes

`backend/api/recognize.py`, `backend/api/scan_jobs.py`, and `backend/services/scan_queue.py` implement the persistent background queue used by the unified scanner. The direct single-card recognition endpoint remains available for API compatibility:

1. Uploads are bounded, sanitized, orientation-normalized JPEGs with metadata removed.
2. Two-to-four batch-eligible photos share one indexed composite provider request. Any missing or uncertain position is retried from its original individual photo.
3. The selected provider extracts name, split local/total collector number, printed set code, regulation mark, type, HP, language, and artist; uncertain small text stays `null`.
4. Candidates are found by querying the locally synced `cards` table and ranked deterministically by local number, language, printed total, set code, regulation mark, artist, and HP. Missing evidence is neutral and contradictions are negative. Broad substring rows from either the local catalogue or live TCGdex are retained only when their complete names match after accent, case, and whitespace normalization, so an unrelated containing name or different card suffix cannot become a confident number match. A (language, name) search pair falls back to one live TCGdex call (`_api_search_fallback` in `backend/api/recognize.py`) when it has no name-compatible local rows, or when a collector number was recognized but none of those rows has that number. The second condition matters when a newly released printing reuses an existing card name before the local sync reaches it. The fallback result is used for that one scan only and is never persisted to `cards`. When every required live fallback is unavailable and no local candidate exists, the scan reports a transient catalogue outage instead of a false "no matches" result. Queued scans save the parsed vision result before matching and reuse it for catalogue-outage retries, so recovery does not repeat the paid extraction. Scan traces tag each search-pair result's `source` as `local` or `api_fallback`, and cached retries mark the extraction source as `queue_cache`.
5. If metadata is inconclusive, conservative pHash can accept a close, clearly separated visual winner without another provider call. It never overrides known contradictions.
6. Individual scans may use the same provider's visual comparison when pHash abstains; composite scans fall back to individual recognition instead.
7. Queue results remain reviewable after restarts. Confirming and adding a
   candidate uses one row-locked database transaction so concurrent tabs cannot
   increment the collection twice. The frontend retains the source Blob before
   that request; when no catalogue/custom artwork exists, it uploads the Blob
   afterward as a best-effort authenticated collection-card photo. Failure does
   not undo the collection add. Confirming/dismissing deletes the queued photo.
   Unreviewed jobs expire after 14 days.

Provider error handling:

- Gemini and OpenAI-compatible providers share the queue contract while retaining provider-specific request formats
- Permanent authentication, billing, model, and request errors stop immediately with fixed actionable messages; arbitrary upstream prose is not returned, logged, or persisted
- Transient provider failures are retried with bounded backoff
- Machine-readable daily-quota `429` responses are separated from short-term limits
- Provider `Retry-After` or `google.rpc.RetryInfo` delays are used exactly when supplied; missing daily delays fall back to one hour and later six-hour intervals
- Quota state is shared by an API-key fingerprint, so concurrent requests using the same key observe one block while different keys stay independent
- Quota retries do not consume the three recognition attempts
- Invalid API keys get a dedicated user-facing message
- Provider defaults and approved models are administrator-controlled; normal users select only enabled choices, while administrators may test an Advanced custom model
- Retired or unavailable models return a fixed model-unavailable message without reflecting provider text
- Temporary Gemini outages are returned clearly instead of leaking as generic backend `500` errors
- Gemini requests send the API key via header instead of the request URL

Additional matching behavior:

- Name suffixes like `EX`, `GX`, `V`, `VMAX`, `VSTAR`, `TAG TEAM`, `BREAK`, and `LV.X` are stripped before search
- Search may fall back from detected card language to English
- Result payload includes recognized metadata and candidate matches, each flagged with `printed_total_mismatch` when its printed set total contradicts the recognized card (the same signal the ranker already uses to demote it)
- `backend/services/scan_candidate_images.py` caches each unresolved review's full-resolution candidate artwork in the shared `ImageCache` table (see `backend/api/images.py`); `match_card_info` fires a bounded, non-blocking prewarm of the top-ranked candidates so the review UI's first look is usually a local cache read. Fetches accept only image responses from the TCGdex HTTPS CDN, and this feature's cache entries are capped.

### Scanner diagnostics

`backend/services/scan_trace.py` is disabled unless `SCAN_TRACE_DIR` points to storage the backend can create and write. Availability alone does not collect data: each user must opt in with `scan_diagnostics_enabled=true`, which is off by default. `SCAN_TRACE_STORAGE_DIR` is the stable cleanup location; standard Docker Compose keeps it at `/app/data/scan-traces` even when new collection is disabled.

For opted-in attempts, one user-scoped JSON trace and sanitized JPEG are stored. Traces contain the selected provider and model, generic prompt, redacted provider response, parsed fields and usage, TCGdex searches, ranked candidates and rank keys, pHash distances, visual-verification response, final mechanism, and errors. Configured credentials are redacted before persistence and are never returned by the settings API.

When a queued candidate is confirmed, its TCGdex card id labels all stored attempts for that job item as ground truth. `backend/scripts/analyse_scan_traces.py` reports top-1 accuracy, retrieval/ranking misses, decision-mechanism performance, pHash outcomes, and optional field-null/failure details.

Turning consent off stops future capture and leaves existing traces unchanged. There is no automatic retention limit. `DELETE /api/settings/scan-diagnostics` is the explicit per-user deletion action; deleting an account revokes in-flight writes and removes its trace subtree as well. Trace directories use mode `0700` and JSON/JPEG files use `0600`. Diagnostics are not included in SQL backups because they are filesystem analysis data.

## Bulk Collection Add

`POST /api/collection/bulk-add` accepts `BulkCollectionAddRequest` with multiple `CollectionItemCreate` items and returns `BulkCollectionAddResponse`:

- `added`: new collection rows created
- `updated`: existing matching rows whose quantity was incremented
- `failed`: items that could not be added
- `errors`: per-card error details

Each item is committed independently, so one invalid or unavailable card does not roll back the rest of the batch. Existing rows are matched by card, variant, language, and current user.

`bulk-add` and `import-csv` ignore the `Idempotency-Key` header (see below).

## Idempotency

Three append operations can be retried safely with an `Idempotency-Key` header, so a client that lost the response can resend the request without applying it twice:

| Route | Scope |
|---|---|
| `POST /api/collection/` | `collection.add` |
| `POST /api/wishlist/` | `wishlist.add` |
| `POST /api/cards/recognize/jobs` | `scan.enqueue` |

Every other route, including `bulk-add` and `import-csv`, ignores the header. Without the header the three routes behave exactly as before and never touch the `idempotency_keys` table.

**Headers.** `Idempotency-Key` is 16-64 characters of `A-Z a-z 0-9 _ -` (one pair of surrounding double quotes is stripped); a UUID works. `X-Expected-User-Id` is an optional integer; on the three routes a value that differs from the authenticated user is rejected with `409 wrong_account`, with or without a key. A replayed response carries `Idempotent-Replayed: true`.

**Semantics.** Results are deduplicated per `(user, key)`. The key row is written in the same database transaction as the business write, and only successful (2xx) results are stored, so a failed request leaves nothing behind and a retry runs again. A key is kept for 14 days (`KEY_TTL`); an expired key is treated as new, and the scheduler removes expired rows hourly. A key reused with a different scope or request fingerprint (the JSON body, or for scans the selection and the SHA-256 of each photo) is rejected. On PostgreSQL an advisory try-lock detects a duplicate that is still running without ever waiting.

| HTTP | `detail.code` | Meaning |
|---|---|---|
| 400 | `idempotency_key_invalid` | `Idempotency-Key` or `X-Expected-User-Id` is malformed |
| 409 | `idempotency_in_progress` | Another request holds the key (sets `Retry-After: 2`); retry shortly |
| 409 | `wrong_account` | `X-Expected-User-Id` does not match the token's user |
| 422 | `idempotency_key_reused` | Same key, different scope or payload |

FastAPI's own validation `422` keeps its array `detail`; the two are told apart by `detail.code`. A restore clears all stored keys (see Manual restore).

**Health.** `GET /api/health` also returns `version`, `api_level` (`1`) and `features` (`["idempotency-v1"]`, from `services/api_info.py`) so clients can tell whether the backend supports replays.

## Notifications

`backend/services/telegram.py` now accepts `user_id` and reads Telegram credentials from that user's `UserSetting` rows first.

### Web push

Optional Web Push for wishlist price alerts, sent next to Telegram from `check_wishlist_alerts`. A push failure never stops Telegram or the alert loop. Design: [PWA_OFFLINE_DESIGN.md](PWA_OFFLINE_DESIGN.md) §6.7.

`push.send_to_user` skips a device that has the app open unless `force=True`. Queued notifications pass `force` unless the app shows the same news itself (`notifications.may_skip_in_foreground`, [PWA.md](PWA.md#while-the-app-is-open)); `send_price_alert` and the test notification always force.

All routes need a signed-in user (`backend/api/push.py`, prefix `/api/push`):

| Route | Purpose |
|---|---|
| `GET /vapid-public-key` | `{"public_key": "<base64url P-256 point>"}` for `pushManager.subscribe` |
| `POST /subscribe` | Body `{endpoint, keys:{p256dh, auth}, user_agent?}`. Upserts by `endpoint` (re-assigns it to the caller, resets the failure count) and returns `{"id": n}` |
| `DELETE /subscribe` | Body `{endpoint}`. Removes only the caller's row. `204` |
| `POST /test` | Sends a test notification to the caller's devices: `{"sent": n, "removed": m}` |

- **Table** `push_subscriptions`: `user_id` (cascade on user delete), unique `endpoint`, `p256dh`, `auth`, `user_agent`, `created_at`, `last_seen_at`, `last_success_at`, `failure_count`.
- **SSRF allow-list.** The server POSTs to the stored endpoint, so `subscribe` accepts only `https` URLs up to 2048 characters on port 443 whose host is `fcm.googleapis.com` or ends in `.push.apple.com`, `.push.services.mozilla.com` or `.notify.windows.com`. IP literals, credentials and every other host return `422`.
- **Keys.** `VAPID_PRIVATE_KEY` (PEM, `
` escapes allowed) overrides the key file, which defaults to `/app/data/auth/vapid_private.pem` (`VAPID_PRIVATE_KEY_FILE` changes the path). Without either, a P-256 key is created once with mode `0600`. The stock `docker-compose.yml` does not pass these variables to the backend, so Compose installs use the key file (add them under `environment:` in an override if needed). `VAPID_SUBJECT` is the contact URL or `mailto:` sent to the push services (default: the project URL). The private key is never logged.
- **Payload.** Declarative Web Push JSON, at most 4096 bytes (`encode_payload_fitted` cuts an over-long body), encrypted end to end. Wishlist price alerts, the daily digest, scans-ready and badge pushes carry the texts built in `services/notifications.py` (see below); the `/test` push and the plain `build_price_alert_payload` ("<card> price alert") carry no prices.
- **Details per notification.** `notification_queue.details` (nullable JSON, added by `ALTER TABLE notification_queue ADD COLUMN IF NOT EXISTS details JSON`) is written by `enqueue(..., details=...)` as the event was: wishlist dips (`card_id`, `name`, `set`, `set_code`, `number`, `price`, `avg30`, `drop_pct`), big movers (same card fields, `price`, `baseline`, `change_pct`), wishlist price alerts (card fields, `price`, `threshold`, `alert_type`), new sets (`name`, `series`), scans ready (`job_id`, `count`) and badges (`badge_id`). `flush_due` builds the push from it: `build_detail_digest_payload`, `build_wishlist_alert_payload`, `build_scans_payload`, `build_badge_payload`. Rows without details (queued before the column) fall back to counts.
- **Privacy switch.** The per-user setting `notify_show_details` (default `true`, a boolean key of the settings API) selects the detailed texts. When it is `false`, `flush_due` sends the earlier content-light texts. Prices are shown in EUR (the stored market currency); there is no per-user conversion helper at send time.
- **Outcomes.** `404`/`410` delete the row; `403` is logged and kept; `429` is skipped; any other failure adds one to `failure_count` and the tenth deletes the row.
- **Dependency.** `pywebpush==2.5.0` (MPL-2.0, used unmodified).

## Migrations

- Migrations are raw SQL statements in `backend/database.py`
- They are idempotent and run on startup
- Automatic pre-upgrade backups run before `init_db()` migrations on existing installs when the app version changes
- Legacy migration comments still mention older columns like `grade` or removed integrations, but the current runtime model and routers do not include eBay functionality

## Achievements registry (engagement P6)

`services/achievements.py` lists every badge: the 20 from `api/social.py` (unchanged, placed on a track and tier by `_LEGACY_PLACEMENT`) plus the new ones in `_NEW`, one place to trim. A tiered family is a run of entries sharing a `family`; each step is its own entry and its own `user_achievements` row. There are eight gym-badge tracks (`TRACKS`); `daily` is empty until P7 adds streak badges. Extra metrics (`extra_stats`) come from one pass over the owned cards plus small counts; they are merged with `_load_user_stats`.

`REGISTRY_VERSION` is stored in `progress_state.state_version`. Each entry has `since`; on an evaluation, badges with `since` above the user's stored version unlock silently (`backfilled`, already seen), so a release that adds badges never floods existing trainers. Genuine unlocks queue one `badges` push each (instant, titled "Badge unlocked" with the badge's English `name` and tier, for example "Species Seeker 50 · Bronze"; "You earned a badge" when the trainer turned off card details), skipped if the trainer sees the sheet first. Every entry carries an English `name` that matches `achievements.*` in `frontend/src/i18n/en.js` (`_LEGACY_NAMES` for the first 20, an argument of `_entry` for the new ones); a unit test fails for an entry without one, and a badge without a name is announced as "a new badge".
