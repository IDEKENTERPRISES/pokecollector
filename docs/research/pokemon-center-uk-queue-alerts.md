# Pokémon Center UK queue alerts: research and recommendation

Research date: 5 December 2026. Research only: no app code was written. Nothing here sent a request to
pokemoncenter.com or to its waiting room. Every fact about the site comes from articles, community tools and
vendor documentation, which are listed under [Sources](#sources).

## Summary

No one, including Pokémon, publishes an official live signal when the online queue opens. Every fast signal
comes from someone else who checks the site: a community alert Discord, a paid monitor, an X account or a
Reddit post. Our server would never contact the site itself. **Recommendation:** set up a small private
Discord server of our own as an inbox. Feed it from one UK queue-alert source that can post into a server we
own: a monitor service that posts to your Discord, or a UK alert server's queue channel that we follow with
Discord's built-in "Follow" feature. A small bot that we run reads only that inbox and tells our backend at
once. The backend sends a high-urgency push straight away to everyone who switched on a new **Pokémon Center
queue alerts** setting. Build the manual part first: an admin **Send queue alert now** button (plus a test
button). It is the fallback, and it is useful on day one. Expected delay from the queue opening to phones is
roughly **15 to 75 seconds** on the automatic path. That is an estimate: most of it is the third party's own
check interval, which we can't verify. The manual path takes 1 to 5 minutes. Cost is **£0 to about £5 a month**.
An optional X API second source would add about $1.50 to $30. The decisions only you can make are listed under
[Questions for the owner](#6-questions-for-the-owner). The biggest is whose alerts you are willing to depend on
and relay to friends.

## Options at a glance

"Delay" is the time from the queue opening to our backend knowing. Add about 2 to 10 seconds to reach the
phone (see [§3.2](#32-web-push-speed-on-iphone)).

| # | Signal | How we'd receive it | Delay (estimate) | UK coverage | Cost / month | ToS / legal risk | Upkeep | Verdict |
|---|--------|--------------------|------------------|-------------|--------------|------------------|--------|---------|
| 1 | Monitor service that posts into **our own** Discord (e.g. StockWatch) | Our bot in our own server (Discord websocket) | ~10–75 s (they check every 5–60 s) | Says it covers the UK; claims one site-wide queue | £0 (60 s checks), £4 (15 s), £20 (5 s) | Low–medium: its terms forbid redistributing access without permission, so ask | Low | **Primary, option A** |
| 2 | UK alert Discord (Galar Alerts, PBST, PokéMart UK…) via **Channel Following** | Same bot; Discord copies their announcement posts into our server | Seconds after they post; their own speed unknown (claims of ~10 s) | UK-focused servers | £0 (some have paid tiers) | Low if their rules allow it; needs joining their server | Medium: only works if they use an announcement channel | **Primary, option B** |
| 3 | You or trusted friends tap **Queue is live** in the app | Admin button | 1–5 min (a person notices first) | Whatever you see | £0 | None | None | **Always: fallback and test** |
| 4 | X accounts (e.g. @pokemondealsuk; US ones such as @PokemonDealsTCG) | X API webhook or stream (pay per post) | Their posting delay, likely 1–5 min | One UK account found; most are US | ~$1–30 | Low (normal paid API use) | Medium: keyword filtering, false alarms | Optional second source |
| 5 | Email alert services (TrackaLacker UK, Pokébeat, TCG Drop Radar) | Inbound email → webhook (Cloudflare Email Worker) or IMAP IDLE | ~1–5 min (TCG Drop Radar: "a few minutes") | TrackaLacker claims UK; others US | £0–$7 | Low–medium (relaying terms) | Low | Fallback / confirmation |
| 6 | Reddit (r/PokemonDealsUK, r/PKMNTCGDeals) | Reddit API (now needs approval) or RSS polling | Minutes (people post after noticing) | UK sub exists | £0 | Medium (API approval and terms) | Medium | Confirmation only |
| 7 | Telegram groups (e.g. "Pokestock") | Would need a user-account bot ("userbot") | Unknown | One UK group mentioned, unverified | £0 | Medium–high (automating a user account) | Medium | Not recommended |
| 8 | Bluesky | Free Jetstream websocket | n/a | No queue-alert accounts found | £0 | Low | Low | Not now (no sources) |
| 9 | Official: Pokémon UK on X, Pokémon Center emails, Early Access invites | n/a | No live queue notices | UK | £0 | None | Low | Heads-up only |
| 10 | Drop calendars and news (pre-order dates) | Admin schedules a heads-up | Hours ahead (a forecast, not a detection) | Mixed | £0 | None | Low | Heads-up only |
| 11 | Polling the waiting-room host (`*.queue-it.net`) | Our server polls | ~5–30 s | Yes | £0 | **High** (see [§1.5](#15-is-the-waiting-room-the-main-site)) | High | **Rejected** unless you rule otherwise; I recommend against |
| 12 | DNS, CDN or certificate logs | n/a | No signal | n/a | n/a | n/a | n/a | **Rejected:** nothing visible changes when a queue opens |
| 13 | Checking pokemoncenter.com (server, phones, browser extension) | n/a | n/a | n/a | n/a | Breaks your rule; site terms | n/a | **Rejected** |

## 1. How the UK queue works today

### 1.1 What is known for sure

- Pokémon Center's international website started sending visitors to a **virtual waiting room** during
  high-traffic periods from **30 January 2025**. The Japanese site has had one for years
  ([SNKRDUNK, 6 Feb 2025](https://snkrdunk.com/en/magazine/2025/02/06/pokemon-tcg-pokemon-center-international-website-implements-queue-system)).
- Pokémon's own UK news page confirms it: Pokémon Center "implements a virtual queue for certain products
  during periods of increased site traffic"
  ([pokemon.com/uk, 27 Mar 2025](https://www.pokemon.com/uk/pokemon-news/update-on-pokemon-trading-card-game-product-availability)).
- Since late October 2025 the queue no longer shows your position or a wait time. Before that, people read
  it from the browser's developer tools or with extensions
  ([CardCodex, 28 Oct 2025](https://cardcodex.com/news/pokemon-center-removes-the-ability-to-see-your-position-in-the-queue/)).
- Pokémon Center support says its agents can't help with the queue
  ([IBTimes UK, 10 Jun 2026](https://www.ibtimes.co.uk/pokemon-center-mega-evolution-preorder-chaos-1802036)).
- Since **10 April 2026** there is an **Early Access** programme. Selected newsletter subscribers in the
  US, Canada and the UK get single-use invitation links for some items, and those links can't be shared
  ([Insider Gaming](https://insider-gaming.com/how-to-sign-up-for-pokemon-center-early-access/),
  [GamesRadar](https://www.gamesradar.com/tabletop-gaming/pokemon-center-tackles-resellers-with-early-access-for-cards-merch-and-more-and-its-about-bloody-time/),
  [Notebookcheck](https://www.notebookcheck.net/Pokemon-Center-s-most-wanted-Ascended-Heroes-box-now-needs-a-secret-email-link-to-buy.1418272.0.html)).
  This matters here: some of the hottest items may now sell through invitations instead of the open queue,
  which makes queue alerts somewhat less valuable for those items.

### 1.2 Which waiting-room system it is (likely Queue-it, not confirmed)

- Pokémon has never named the vendor.
- Three open-source monitors on GitHub say the waiting room is **Queue-it**. They describe a redirect to a
  `queue-it.net` address and a `QueueITAccepted…` cookie
  ([pkmn-alert](https://github.com/vincentp7212/pkmn-alert), [pkc-monitor](https://github.com/PavanB9/pkc-monitor),
  [checkup](https://github.com/Tylersgivens/checkup)). One of them says Queue-it has been in use
  "since early 2025". The Pokemon Hunter tracker also mentions "queue-it integration" indicators
  ([Pokemon Hunter](https://pokemonhunter.com/pokemon-center-drop-tracker)). Queue-it's own cookie statement
  documents a cookie named `QueueITAccepted-SDFrts345E-V3_{eventId}`
  ([Queue-it cookie statement](https://queue-it.com/cookie-statement-user)), which fits.
- CardCodex mentions an `Incapsula_Resource` request on the queue page. Incapsula is Imperva's bot
  protection. The same READMEs also name Akamai and DataDome. The most likely picture is **a Queue-it
  waiting room behind separate bot protection**. The bot-protection vendors are uncertain and the sources
  disagree.

**Confidence:** moderate that it is Queue-it, low on the bot-protection details. None of this changes the
recommendation, because we don't touch either.

### 1.3 How a queue starts: scheduled drops and sudden ones

Queue-it supports two modes ([Queue-it: how it works](https://www.queue-it.com/how-does-queue-it-work/),
[24/7 protection](https://queue-it.com/product/24-7-protection/)):

- **Scheduled:** a pre-queue with a countdown. At zero, everyone already waiting is shuffled like a raffle,
  and later arrivals join the back.
- **Safety net:** the room sits idle and switches on "the instant traffic exceeds the threshold you've set".

Both have been seen at Pokémon Center:

- **Planned launches:** pre-orders for Mega Evolution opened behind a queue at about 11am MST on 15 July 2025
  (7pm UK) ([ComicBook](https://comicbook.com/gaming/news/pokemon-tcg-mega-evolution-pokemon-center-queue)).
  The Pitch Black pre-orders on 10 June 2026 came with hours-long queue trouble
  ([IBTimes UK](https://www.ibtimes.co.uk/pokemon-center-mega-evolution-preorder-chaos-1802036)).
- **Surprise queues:** on 8 September 2025, from about 6pm UK time, everyone visiting the site was queued
  with "no formal announcement". Millions waited for hours, then found nothing new on sale
  ([Wargamer](https://www.wargamer.com/pokemon-trading-card-game/millions-in-queue)). **False alarms are
  real:** a queue does not always mean a drop.
- **Timing:** US-focused trackers call Monday to Wednesday, 11am to 2pm Eastern, "the usual window" for
  stock ([TCG Drop Radar](https://buttondown.com/tcgdropradar/archive/)). That is 4pm to 7pm UK time. One
  tracker log counts 19 queue openings and calls it "an incomplete historical sample"
  ([TCG Drop Radar guide](https://tcgdropradar.com/blog/pokemon-center-restock-guide/)). Another source says
  waits run from about 1 minute to 2 hours
  ([TrackaLacker](https://www.trackalacker.com/articles/news/pokemon-center-restocks), search snippet only;
  the site blocks automated reading).

### 1.4 UK versus US: one queue or two? (unknown)

- The UK store is a path on the same website (`pokemoncenter.com/en-gb`), not a separate domain
  ([NME on the UK launch](https://www.nme.com/news/pokemon-center-online-site-soft-launches-in-the-uk-3116464)).
- One UK tracker says "there is a single queue across the whole site", so UK visitors hit the same gate as
  the US ([StockWatch](https://stock-watch.co.uk/pokemon/queue-status)). That is unconfirmed.
- The UK store does run partly on its own. It had UK-only payment problems and a six-day maintenance
  shutdown around Delta Reign in November 2026
  ([Wargamer](https://www.wargamer.com/pokemon-trading-card-game/delta-reign-preorders-delay)), and
  UK-only delays for 30th Celebration orders in September 2026
  ([Dexerto](https://www.dexerto.com/pokemon/pokemon-center-uk-delays-30th-celebration-etb-orders-by-two-months-on-release-day-3409715/)).
  Queue-it can protect some paths and not others, so a UK-only or US-only queue is technically possible.

**Practical consequence:** most fast public reports are US-centric. We should label each alert with what
the source actually said ("reported for the UK store" or "reported for the US store; usually the whole
site"). You decide whether US-only reports should alert UK users ([question 5](#6-questions-for-the-owner)).

### 1.5 Is the waiting room "the main site"?

- **Facts.** By default a Queue-it waiting room is served from Queue-it's own domain (`[customer].queue-it.net`),
  which a Danish company runs, not Pokémon. A customer can also put it on their own subdomain
  ([Queue-it cookie statement](https://queue-it.com/cookie-statement-user)). The community monitors report a
  redirect to `queue-it.net`, so on paper it is a **different host owned by a different company**.
- **But in practice it is Pokémon Center's front door.** Its only job is to hold Pokémon Center's own
  visitors. To find the right waiting-room address you would have to read it from pokemoncenter.com, which is
  off limits.
- **ToS and rate limits.**
  - One monitor's README says "Pokemon Center's Terms of Use prohibit automated access"
    ([pkmn-alert](https://github.com/vincentp7212/pkmn-alert)). I could not read the terms themselves,
    because reading the site was off limits. You can check the Terms of Use link in the site's footer in
    your own browser.
  - Queue-it is built to spot exactly this kind of polling. It can hard-block data-centre traffic, flags
    "aggressive IPs" and repeated access, and counts holding several places in line as abuse
    ([Queue-it bots and abuse](https://queue-it.com/developers/bots-abuse-management/),
    [24/7 protection](https://queue-it.com/product/24-7-protection/)).
  - A request to the waiting room may also take a place in line, which would distort the queue for real
    fans.
  - Queue-it's REST APIs, including the waiting-room state, are for the customer (Pokémon) and need their
    subscription and keys ([Queue-it developers](https://queue-it.com/developers/rest-api/)). I found no
    public status page that says whether a given customer's queue is open.

**My recommendation:** treat the waiting room as part of the main site and stay off it. This is
[question 1](#6-questions-for-the-owner) for you.

## 2. Signals that don't contact pokemoncenter.com

An honest framing first: every fast signal below exists because **someone else** checks the site. Our
server would not, but we would be relying on people who do. This is [question 2](#6-questions-for-the-owner).

### 2.1 Official Pokémon channels: heads-up only

- No official channel announces that a queue has opened. The surprise queue of September 2025 came with "no
  formal announcement", and fans learned about it from Reddit and Discord
  ([Wargamer](https://www.wargamer.com/pokemon-trading-card-game/millions-in-queue)). The July 2025 pre-order
  queue was first reported by a community X account, not by Pokémon
  ([ComicBook](https://comicbook.com/gaming/news/pokemon-tcg-mega-evolution-pokemon-center-queue)).
- Pokémon UK's X account announces products and events, not queues. I found no official Pokémon Center app
  for the UK.
- The newsletter ("Get Email Updates" at the bottom of the site) brings product news and, for some
  subscribers, Early Access invitations. Those are personal, single-use links, so they can't be relayed.
- **Use:** an admin can schedule a heads-up push when a pre-order date is announced ("Pre-orders for X are
  expected today. Switch on queue alerts if you want them"). That is a forecast, not detection.

### 2.2 UK community Discord servers: fast, if we can receive them properly

- UK servers that advertise Pokémon Center queue alerts include:
  - **Galar Alerts** ([listing](https://discordbotlist.com/servers/galar-alerts/join));
  - **PBST | Pokemon TCG Buy/Sell/Trade UK**, about 26,000 members, free queue alerts
    ([listing](https://discord.com/servers/pbst-pokemon-tcg-buy-sell-trade-uk-1105475761948860496));
  - **PokéMart UK – Restock Alerts** ([listing](https://discord.com/servers/pokemart-uk-restock-alerts-1350554582258028644));
  - **PokemonStockUK** ([listing](https://discordbotlist.com/servers/pokemonstockuk-1403310541174341813)).
  
  Oaklabs claims alerts "within 10 seconds" for restocks
  ([listing](https://discord.com/servers/oaklabs-poke-alerts-1346464450697363598)). All of these claims are
  self-reported marketing.
- **How we could receive them legitimately:**
  1. **Channel Following.** Discord lets you "Follow" another server's *announcement* channel into a channel
     of a server you own. Discord then copies each published post into your channel through a webhook
     ([Discord support](https://support.discord.com/hc/en-us/articles/360028384531)). Our own bot sits in our
     own server and reads those copies in real time. This only works if the alert server posts queue alerts in
     an announcement channel and publishes them, which they choose to do ("admins choose which posts are
     published"). Some alert servers do, many don't. We can't know until someone joins.
  2. **Ask the server's admins** to add our bot or to give us a webhook. That is their consent, so it is fine.
- **Not allowed:** reading a server with an automated *user* account ("self-bot"). Discord forbids it and
  bans accounts for it ([Discord: self-bots](https://support.discord.com/hc/articles/115002192352)).
- A bot in our own server needs Discord's "message content" permission to read the copied posts. Apps with
  fewer than 10,000 users switch it on in the developer portal without review
  ([Discord docs](https://docs.discord.com/developers/gateway/getting-started-with-privileged-intent-review)).
- **Delay:** Discord delivers to bots over a live websocket, so we know within about a second of their post.
  The total delay is mostly theirs.
- **Risk and upkeep:** their rules may forbid relaying, they can stop or change channels at any time, and
  message wording changes, so the parser needs care.

### 2.3 Monitor services: the most direct automatic feed

| Service | UK? | Delivers by | Speed claimed | Price | Notes |
|---------|-----|-------------|---------------|-------|-------|
| [StockWatch](https://stock-watch.co.uk/pokemon/queue-status) | Yes; says one site-wide queue | Email, browser push, or **posts in your own Discord** | Board checks every 30 s, "within a minute"; alerts every 60 s (free), 15 s (£4/mo), 5 s (£20/mo) | £0 / £4 / £20 a month | UK-built, "early access / pre-launch". [Terms](https://stock-watch.co.uk/terms) ban using outputs for checkout bots and ban "resell or redistribute access" without authorisation. Its "recent queue activity" showed nothing yet when read. |
| [TrackaLacker](https://www.trackalacker.com/uk/products/showcase/pokemon-center-queue-monitor) | Has a UK queue monitor | Email, iOS app | Not stated | Free app; details unread | The site blocks automated reading. Facts come from search snippets. |
| [Pokemon Hunter](https://pokemonhunter.com/pokemon-center-drop-tracker) | UK, DE, US | Email newsletter | Not stated | Free | Status stamp was over a month old when read. Treat as unreliable. |
| [Pokébeat drop alert](https://pokebeat.gumroad.com/l/pcda) | Not stated | Email | "Instant" | $7/mo | Page content barely readable. Not affiliated with Pokémon. |
| [TCG Drop Radar](https://buttondown.com/tcgdropradar/archive/) | US only | Email newsletter | "opened a few minutes ago" | Free | Two queue emails between Sep and Nov 2026. Too slow and too US-centric to be the primary. |

- **How we'd receive them:**
  - StockWatch posts into our Discord, where our bot reads it. That is the same path as §2.2, so one bot
    serves both.
  - Email alerts can go to an address whose mail goes straight to a webhook (Cloudflare Email Routing to an
    Email Worker is free and calls our backend within seconds;
    [Cloudflare Email Routing](https://developers.cloudflare.com/email-routing/),
    [limits](https://developers.cloudflare.com/email-routing/limits/)). Another option is a mailbox we watch
    with IMAP IDLE.
- **Risk:** relaying a paid alert to 10 to 30 friends may count as "redistributing access", so ask the
  service first ([question 3](#6-questions-for-the-owner)).

### 2.4 X (Twitter) accounts

- Community accounts post queue news: @pokemondealsuk ("Pokémon Deals, Stock & News UK";
  [Dexerto](https://www.dexerto.com/pokemon/pokemon-center-uk-delays-30th-celebration-etb-orders-by-two-months-on-release-day-3409715/)),
  and in the US @PokemonDealsTCG, @PokemonTCGIntel and @PokemonFindr
  ([ComicBook](https://comicbook.com/gaming/news/pokemon-tcg-mega-evolution-pokemon-center-queue),
  [IBTimes UK](https://www.ibtimes.co.uk/pokemon-center-mega-evolution-preorder-chaos-1802036)).
- The X API is now pay-per-use with no minimum: **$0.005 per post read**, and the filtered stream bills each
  post it delivers ([X API pricing](https://docs.x.com/x-api/getting-started/pricing),
  [billing](https://docs.x.com/x-api/fundamentals/post-cap)). Following 1 to 3 accounts that post 10 to 200
  times a day costs about **$1.50 to $30 a month**. Stream availability on the cheapest plan is implied by the
  docs, not stated, so check in X's developer console before building.
- **Delay:** as fast as the account posts. Human-run accounts post minutes after the queue opens. Accounts
  fed by bots may post in under a minute.
- **Risk:** low (ordinary paid API use; we would send our own short text, not copy their post). False alarms
  are the main issue, because these accounts also post "queue ended" and "no queue today", so the parser must
  be strict.
- **Verdict:** a good optional **second source** to confirm or cover gaps, not the primary.

### 2.5 Reddit

- r/PKMNTCGDeals carried a "pokemon_center_queue_is_up" post soon after the September 2025 queue appeared
  ([Wargamer](https://www.wargamer.com/pokemon-trading-card-game/millions-in-queue)). A UK subreddit,
  r/PokemonDealsUK, is also active ([Wargamer](https://www.wargamer.com/pokemon-trading-card-game/delta-reign-preorders-delay)).
- New Reddit API credentials now need approval under Reddit's "Responsible Builder Policy". Sources disagree
  on the dates and limits ([Activepieces](https://www.activepieces.com/blog/reddit-api-access-in-2026-how-to-get-started),
  [redditapis.com](https://www.redditapis.com/reddit-responsible-builder-policy)), so treat this as unsettled.
- **Delay:** minutes, because a person has to notice and post. **Verdict:** confirmation only.

### 2.6 Telegram and Bluesky

- **Telegram:** one UK group, "Pokestock", is recommended on a HotUKDeals thread (unverified). Telegram bots
  can only read a group or channel when its admin adds them. Doing it without them means a "userbot", an
  automated personal account, which needs a new account and is a grey area. **Not recommended.** (Sending
  *to* users by Telegram is different. The app already does that; see [§3.3](#33-foreground-skip-force-and-quiet-hours).)
- **Bluesky:** its public "Jetstream" feed is a free live websocket, technically ideal. I found **no**
  Bluesky account posting Pokémon Center queue alerts, so there is nothing to follow today.

### 2.7 Waiting-room provider endpoints: rejected

See [§1.5](#15-is-the-waiting-room-the-main-site). Queue-it offers no public "is this customer's queue open"
status. The private APIs belong to Pokémon. The connector configuration file is for Pokémon's own servers
([Queue-it .NET connector](https://queue-it.com/developers/connectors/net-connector/)). Polling the waiting
room would need addresses taken from the main site and may take a queue place. It is also exactly the
pattern Queue-it's bot detection flags. **Rejected** unless you decide otherwise, and even then I advise
against it.

### 2.8 DNS, CDN and certificate logs: rejected

A Queue-it room switching on is a state change inside Queue-it and Pokémon's servers. Each visitor is
redirected per request. DNS records, CDN routing and TLS certificates stay the same, so there is nothing to
watch from outside without making web requests. This is my reasoning, not a tested result. I found no source
describing a DNS or CDN signal. **Rejected.**

### 2.9 Techniques rejected on principle

- **Any request to pokemoncenter.com**, from our server, from users' phones (the app checking for them) or from
  a browser extension. It breaks your rule, the site's terms reportedly forbid automated access, and browsers
  would block it across sites anyway.
- **Queue-position tools, refreshing tricks, multiple tabs or devices, proxies to look like many visitors.**
  These help skip or game the queue. Pokémon's own guidance is to keep the queue page open and wait
  ([TCG Drop Radar guide](https://tcgdropradar.com/blog/pokemon-center-restock-guide/),
  [SNKRDUNK](https://snkrdunk.com/en/magazine/2025/02/06/pokemon-tcg-pokemon-center-international-website-implements-queue-system)).
- **Anything that buys automatically or pre-fills checkout.** That is scalping tooling, and StockWatch's terms
  ban using its alerts for it.
- **Discord self-bots or scraping servers we haven't been invited to read.** Discord forbids it.

## 3. From the signal to a phone, fastest

### 3.1 How the backend should receive and confirm signals

- **One intake, many small adapters.** Add one internal endpoint, `POST /api/queue-alerts/signal`, signed with
  a shared secret (HMAC). Each source has a tiny adapter that calls it:
  - **Discord relay:** a small bot container next to the backend. It only makes outbound connections, to the
    Discord gateway and to the backend, so nothing new is exposed to the internet.
  - Optionally, an email worker and an X webhook.
  
  The backend never talks to Discord, X or email itself, so a broken adapter can't hurt the app.
- **Store every signal** (source, time, raw text, region found, verdict) for the admin status card and for
  tuning.
- **Decide** with simple rules:
  - **Trusted sources** (a dedicated queue feed with predictable wording, such as a monitor posting into our
    Discord) **alert on the first signal**. Speed is the point, and a rare false alarm costs a user a minute.
  - **Free-text sources** (X, Reddit, general chat) need either **two independent sources within 5 minutes**
    or one tap from an admin to confirm.
  - Messages that say "queue ended", "no queue", "test" or "rumour", and old messages (more than 10 minutes
    old when received), never alert.
- **One alert per queue "episode".** After an alert, ignore further "queue live" signals for about 45 minutes
  (setting). A new alert after that is a new episode. Optionally send a quiet follow-up push when a trusted
  source says the queue has ended.
- **Don't wait for the 30-second flush.** Today every notification goes into `notification_queue`, and the
  scheduler sends due rows every 30 seconds (`backend/services/scheduler.py`, `flush_due` in
  `backend/services/notifications.py`). Admin announcements wait for it too. Queue alerts should send
  **immediately** from the intake request (in a background task), and still write `notification_queue` rows
  already marked sent, so history and the admin status stay correct. That removes up to 30 seconds.
- **Fan out in parallel.** `push.send_to_user` sends to each device one after another, with a 10-second
  timeout per send (`backend/services/push.py`). For queue alerts, send the HTTP requests in a small thread
  pool and apply the outcomes (failures, removed subscriptions) to the database afterwards on the main
  thread. For 20 to 50 devices that is about 1 to 2 seconds instead of possibly 10 or more.

### 3.2 Web Push speed on iPhone

- **Urgency: high.** Apple's web push service accepts the `Urgency` header (`very-low`, `low`, `normal`,
  `high`). Its documentation says: "To attempt to deliver the notification immediately, specify `high`"
  ([Apple](https://developer.apple.com/documentation/usernotifications/sending-web-push-notifications-in-web-apps-and-browsers)).
  The app sends `Urgency: normal` for everything today (`_send_one` in `backend/services/push.py`), which lets
  Apple wait for a power-friendly moment. Queue alerts should send `high`. Other notifications can stay as they
  are.
- **Short TTL.** The app uses a TTL of 86,400 seconds (one day) for everything. A queue alert that arrives
  hours late is just noise, so use about **600 seconds** for queue alerts: delivered within 10 minutes or
  dropped. Apple rejects a TTL of 0 ("missing or isn't a positive number").
- **Topic header.** Apple supports `Topic`, up to 32 characters. Sending queue alerts with one topic such as
  `pc-queue` means a newer alert replaces an older undelivered one for a phone that was offline, instead of
  stacking up.
- **No time-sensitive or critical level for web apps.** Native apps can mark a notification "time sensitive"
  to break through Focus. I found **no** support for that in web push: Apple's web push documentation and
  WebKit's announcement mention none. WebKit says Home Screen web app notifications "integrate with Focus"
  ([WebKit](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/)), so the user's own
  settings decide. The queue-alert settings row should tell users to add PokéCollector to the allowed apps of
  their Focus modes, and to keep it out of Scheduled Summary.
- **Must always show a notification.** Safari revokes push permission for sites that push without showing
  one ([Apple](https://developer.apple.com/documentation/usernotifications/sending-web-push-notifications-in-web-apps-and-browsers)).
  The service worker already always shows one (`frontend/src/sw/sw.js`), and that must stay true for queue
  alerts.
- **Delivery time.** There is no published benchmark for iPhone web push. Apple's servers accept a push in
  well under a second ([Knock benchmark](https://knock.app/push-api-benchmarks/apns)). A developer measured
  device delivery for VoIP pushes at about 0.8 seconds on average and about 2 seconds at the 95th percentile
  ([Apple forums](https://developer.apple.com/forums/thread/825224)). Apple's forums also show occasional
  tails of several minutes ([Apple forums](https://developer.apple.com/forums/thread/762088)). **Estimate:**
  1 to 5 seconds normally for a high-urgency push. We should measure it in the nonprod test
  ([§5.4](#54-nonprod-test-plan)).
- **Tap target.** The service worker only opens same-origin links (`safeNavigateUrl`). So the push should
  open an in-app page such as `/queue-alert`, with a large **Open Pokémon Center UK** button, the time of the
  alert, the source, and Pokémon's own advice to keep the queue page open and not refresh. The user's tap
  opens the store in Safari. That is a normal visit by the user, not by us.

### 3.3 Foreground skip, force and quiet hours

**Recommendation: queue alerts use `force=True` (ignore the "app is open" rule) and also show an in-app
banner.**

- The skip exists because the app shows the news itself while it is open. That holds for badges and swaps,
  not for an outside event the user can only act on somewhere else.
- The skip is a guess, and it can be wrong. A device counts as "in the foreground" for up to 60 seconds after
  its last heartbeat (`PUSH_FOREGROUND_WINDOW_SECONDS`, heartbeats every 30 seconds,
  `frontend/src/pwa/presence.js`). The "background" report is a best-effort request that can fail when iOS
  freezes the page, so a user who just locked the phone can miss the push. For this alert, a missed push is
  costly and a duplicate is cheap.
- **In-app banner:** reuse the existing Home banners (`Banner` model, `alert` style, audience "some" = the
  opted-in users, `ends_at` about 45 minutes). The alert is then also visible inside the app, whether or not
  iOS shows the system banner over the open app.
- **Quiet hours:** queue alerts are opt-in, and the point is speed. They should ignore quiet hours by default,
  the same way urgent admin announcements already do (`urgent=True` in `notifications.enqueue`). A small
  "Respect my quiet hours" switch under the setting covers people who disagree. This is
  [question 7](#6-questions-for-the-owner).
- **Telegram:** users who have Telegram set up (`services/telegram.py`) could get the alert there too, as a
  second path. Announcements already do this.

### 3.4 Per-user setting and admin buttons

- **Setting:** a new notification category **Pokémon Center queue alerts**, **off by default**. Settings ›
  Notifications gets a row: "Get a notification as soon as a queue starts on the Pokémon Center UK website.
  Unofficial; based on community reports; can be wrong."
- **Admin card** (Settings › Administrator › Queue alerts):
  - **Send test queue alert:** to your own devices only, through the same path (high urgency, short TTL,
    force), marked "TEST". This is the button you asked for.
  - **Send queue alert now:** the manual relay to every opted-in user, after a confirmation step ("This alerts
    N trainers"). It goes through the same episode rule, so two admins can't double-send.
  - **Sources status:** each source with its last message seen, the last alert, and whether the Discord relay
    is connected.
  - Optional later: let named trusted friends ("reporters") use **Send queue alert now** too.

## 4. Recommendation

**Primary: our own Discord inbox plus a relay bot.**

1. You create a private Discord server, for example "PokéCollector alerts", with a `#queue-feed` channel.
2. Feed it from **one** source you approve:
   - **A.** A monitor that posts into your Discord. StockWatch's free tier checks every 60 seconds; £4 a month
     checks every 15 seconds.
   - **B.** A UK alert server's queue announcement channel, followed into `#queue-feed`. This needs joining
     that server and, ideally, its admins' OK.
3. A small relay bot that we write runs next to the backend, in the same Docker stack on the T340. It reads
   only `#queue-feed` and posts each message to the backend's intake.
4. The backend decides (trusted source: alert at once) and sends right away: high-urgency push, 10-minute
   TTL, ignoring the "app is open" rule. It also shows an in-app banner and, optionally, sends Telegram.

**Fallback, always on:** the admin **Send queue alert now** button. Optional second automatic source: 1 to 3
X accounts through the X API, or an email alert into an email worker.

**Expected end-to-end delay (estimates):**

| Step | Delay |
|------|-------|
| Queue opens → third party notices | 5–60 s (their check interval; 15 s on StockWatch's £4 tier) |
| Their post → our Discord → our bot | about 1 s |
| Bot → backend decides | under 1 s |
| Backend → Apple → phone (high urgency) | about 1–5 s, occasionally minutes |
| **Total, automatic path** | **about 15–75 s typical** |
| Manual path (you see it, tap the button) | 1–5 min |

**Monthly cost:**

- Discord, the bot, Cloudflare email routing and the app's own push are all £0, and the bot runs on the T340
  with negligible load.
- A monitor subscription would cost £0 to £4 (£20 for 5-second checks).
- An X API second source would add about $1.50 to $30.
- **Recommended setup: £0 to about £5 a month.**

**Risks:**

- **Dependence on third parties.** They can stop, change their message format, rate-limit us or refuse
  relaying. Their speed and accuracy are self-reported. Mitigation: the source status card, the manual
  button, and a second source if needed.
- **False alarms.** Pokémon has opened queues with nothing new to buy (September 2025). The alert text should
  say "A queue has started" and never "Stock is live".
- **UK or US ambiguity** ([§1.4](#14-uk-versus-us-one-queue-or-two-unknown)).
- **iPhone delivery is best effort.** Focus modes, Scheduled Summary, Low Power Mode and dropped
  subscriptions can delay or hide an alert. No web push setting overrides Focus.
- **Lower value for hot items.** Early Access may route the hottest items away from the open queue.
- **Alert fatigue.** Keep it opt-in, one alert per episode, no "stock" alerts.

## 5. Implementation plan for this codebase

Phases follow the usual process: branch from `nonprod`, test on nonprod, and your OK before anything reaches
`deploy`.

### 5.1 Phase 1: manual alerts, works without any third party

Backend:

- `backend/services/push.py`: add optional `urgency`, `ttl` and `topic` arguments to `_send_one` and
  `send_to_user`. The defaults stay `normal` and 86,400 s, so nothing else changes. pywebpush already takes
  `ttl` and `headers`. Add a parallel fan-out helper for queue alerts: HTTP sends in a thread pool, then
  database outcomes applied in one place.
- `backend/services/notifications.py`: add `"pc_queue": Category("pc_queue", False, INSTANT, "/queue-alert",
  "queue alert")` and a `build_queue_alert_payload`. Leave it out of digests.
- New `backend/services/queue_alerts.py`:
  - `start_episode(source, region, text, by_admin)`: applies the episode and cooldown rule, writes the
    records, sends now to opted-in users (`force=True`, urgency `high`, TTL from a setting, topic
    `pc-queue`), creates the Home banner, and optionally sends Telegram.
  - `send_test(user)`: same path, your devices only.
- `backend/models.py` plus a migration, in the same style as earlier additions:
  - `QueueAlertEpisode` (id, started_at, source, region, by_admin_user_id, sent and skipped counts, ended_at);
  - `QueueSignal` (id, received_at, source, raw_text trimmed, region, verdict, episode_id).
- New `backend/api/queue_alerts.py`, admin only: `POST /api/admin/queue-alerts/test`,
  `POST /api/admin/queue-alerts/send`, `GET /api/admin/queue-alerts/status`. Each action is written to the
  audit log, like banners and admin notifications.
- Settings (env, passed through all compose files; PR #207 is the reminder):
  - `QUEUE_ALERTS_ENABLED` (default `false`);
  - `QUEUE_ALERT_TTL_SECONDS` (default 600);
  - `QUEUE_ALERT_COOLDOWN_MINUTES` (default 45);
  - `QUEUE_ALERT_BANNER_MINUTES` (default 45).

Frontend:

- `frontend/src/components/pwa/NotificationPrefs.jsx`: a new `pc_queue` row (fallback `false`), with the
  Focus tip in its description. Add strings to `frontend/src/i18n/en.js` and the other locales.
- A new `/queue-alert` page with the alert time, source, an **Open Pokémon Center UK** link (opens Safari),
  "keep the queue page open and don't refresh", and an "unofficial" note.
- An admin card (`QueueAlertsCard.jsx`) next to `SendNotificationCard.jsx`: test, send now (with
  confirmation), and status.
- `frontend/src/sw/sw.js`: optionally pass a notification `tag` (`pc-queue`) from the payload so a repeat
  replaces the earlier notification on screen. Keep the "always show a notification" rule.

Tests (unit and targeted locally; full suites in CI):

- `backend/tests/test_queue_alerts.py`:
  - opt-in respected (off by default);
  - `force=True` reaches a device that reports foreground;
  - quiet hours ignored by default;
  - one alert per episode and cooldown;
  - the admin test goes only to the admin;
  - audit rows written.
- `backend/tests/test_push.py`: `webpush` called with `Urgency: high`, the TTL setting and `Topic` for queue
  alerts, and unchanged headers for everything else.
- `backend/tests/test_compose_env_passthrough.py`: the new env vars.
- Frontend: `NotificationPrefs.test.jsx` (new row), an admin card test, and a targeted Playwright spec for
  the settings row and the test button, with the API mocked.

### 5.2 Phase 2: automatic intake and the Discord relay

- `POST /api/queue-alerts/signal`: internal and HMAC-signed (`QUEUE_ALERT_INGEST_SECRET`), with a small body
  of source id, message id, text and time. Rate-limit it per source. It runs the decision rules in
  [§3.1](#31-how-the-backend-should-receive-and-confirm-signals).
- Sources are configured in admin settings, not code. Each has an id, a display name, a trust level
  (`trusted` or `confirm`), a region hint, and include and exclude keywords.
- New `queue-relay/` service, a small Python container using discord.py:
  - one bot token, reading only the configured channel IDs in your server;
  - message content intent switched on;
  - forwards each new message to the intake;
  - reconnects by itself;
  - sends a heartbeat so the status card shows "relay connected".
  - Its only outbound hosts are Discord and the backend's internal address. A test asserts that the relay's
    code and config contain no `pokemoncenter.com` or `queue-it.net` address.
- Add the service to `docker-compose.yml`, `docker-compose.nonprod.yml` and `docker-compose.portainer.yml`,
  off unless `QUEUE_RELAY_DISCORD_TOKEN` is set.
- Tests: parser and decision tests with sample messages (trusted live, "queue ended", US-only, old message,
  duplicate, two weak sources within 5 minutes), plus an HMAC rejection test.

### 5.3 Phase 3: optional extras

- A second source: an X API stream or webhook for 1 to 3 accounts, or an inbound email worker. Each is just
  another adapter posting to the same intake.
- Trusted reporters: let named users use **Send queue alert now**.
- A heads-up push for announced pre-order days, set by an admin.

### 5.4 Nonprod test plan

None of these steps contacts pokemoncenter.com.

1. Create a private **test** Discord server and channel. Point the nonprod relay at it with a separate bot
   token. Set `QUEUE_ALERTS_ENABLED=true` on nonprod only.
2. Turn on queue alerts on two or three test iPhones (Home Screen app, notifications allowed).
3. Post made-up messages in the test channel, such as "TEST: Pokémon Center UK queue is live". Check that:
   - the push arrives on a locked phone, on a phone with the app open (force) and on a phone in a Focus mode
     that allows the app;
   - the Home banner appears;
   - the `/queue-alert` page opens from the notification.
4. **Measure the delay.** The server records when the signal arrived and when each push was accepted. The
   `/queue-alert` page shows the push's send time next to the time the phone opened it. Run 10 times and note
   the median and the slowest.
5. Check the rules:
   - a second "live" message gives no second push;
   - "queue ended", "no queue today", a US-only message (per your answer to question 5) and an hour-old message
     give no push;
   - after the cooldown, a new message gives a new alert.
6. Check the admin card: **Send test queue alert** reaches only you, **Send queue alert now** asks for
   confirmation and reaches every opted-in tester, and the status card shows the relay as connected.
7. Stop the relay container: the status card shows it as disconnected, and the manual button still works.
8. Nobody needs to tap **Open Pokémon Center UK** during testing. If someone does, that is an ordinary visit
   by a person, not by the server.

## 6. Questions for the owner

1. **Does the waiting room count as the main site?** It is on Queue-it's domain (`*.queue-it.net`), run by a
   different company, but it exists only to hold Pokémon Center's visitors. My recommendation: treat it as off
   limits.
2. **Are you comfortable relying on third parties who themselves check pokemoncenter.com?** Our server never
   would, but every fast signal comes from someone who does.
3. **Which source may we use, and may we relay it to friends?**
   - (A) A monitor service such as StockWatch posting into your Discord: free, or £4 a month for 15-second
     checks. Its terms ban redistributing access without permission, so you may need to ask them.
   - (B) Joining a UK alert Discord (Galar Alerts, PBST, PokéMart UK…) and following its queue channel,
     ideally with its admins' OK.
4. **Paid services:** is up to about £5 a month acceptable? Is up to about $30 a month for an X API second
   source acceptable?
5. **Should US-only queue reports alert UK users?** The site probably has one queue, but that is unconfirmed.
6. **First trusted signal, or wait for two?** I recommend the first, for trusted sources only.
7. **Should queue alerts ignore quiet hours and the "app is open" rule?** I recommend yes to both, with a
   per-user "respect my quiet hours" switch.
8. **Who may send a manual alert:** admins only, or named trusted friends too?
9. **Are you happy to create and own a private Discord server and a Discord bot** (free) for the relay?
10. **Should alerts also go to users who have Telegram set up?**

## Sources

Pokémon Center queue: facts, history and vendor

- Pokémon UK, "Update on Pokémon Trading Card Game Product Availability", 27 Mar 2025: https://www.pokemon.com/uk/pokemon-news/update-on-pokemon-trading-card-game-product-availability
- SNKRDUNK, "Pokémon Center International Website Implements Queue System", 6 Feb 2025: https://snkrdunk.com/en/magazine/2025/02/06/pokemon-tcg-pokemon-center-international-website-implements-queue-system
- Wargamer, millions in a queue for nothing (Sep 2025): https://www.wargamer.com/pokemon-trading-card-game/millions-in-queue
- ComicBook, Mega Evolution pre-order queue (15 Jul 2025): https://comicbook.com/gaming/news/pokemon-tcg-mega-evolution-pokemon-center-queue
- IBTimes UK, Pitch Black pre-order queue chaos (10 Jun 2026): https://www.ibtimes.co.uk/pokemon-center-mega-evolution-preorder-chaos-1802036
- CardCodex, queue position removed (28 Oct 2025): https://cardcodex.com/news/pokemon-center-removes-the-ability-to-see-your-position-in-the-queue/
- Proof (identity-verification vendor) blog on drops: https://www.proof.com/blog/why-you-cant-get-pokemon-center-drops
- Wargamer, Delta Reign UK delay (Nov 2026): https://www.wargamer.com/pokemon-trading-card-game/delta-reign-preorders-delay
- Dexerto, UK 30th Celebration delay (16 Sep 2026): https://www.dexerto.com/pokemon/pokemon-center-uk-delays-30th-celebration-etb-orders-by-two-months-on-release-day-3409715/
- NME, UK online store soft launch: https://www.nme.com/news/pokemon-center-online-site-soft-launches-in-the-uk-3116464
- Early Access: https://insider-gaming.com/how-to-sign-up-for-pokemon-center-early-access/ ,
  https://www.gamesradar.com/tabletop-gaming/pokemon-center-tackles-resellers-with-early-access-for-cards-merch-and-more-and-its-about-bloody-time/ ,
  https://www.notebookcheck.net/Pokemon-Center-s-most-wanted-Ascended-Heroes-box-now-needs-a-secret-email-link-to-buy.1418272.0.html
- GitHub monitors (READMEs only): https://github.com/vincentp7212/pkmn-alert , https://github.com/PavanB9/pkc-monitor , https://github.com/Tylersgivens/checkup

Queue-it

- How it works: https://www.queue-it.com/how-does-queue-it-work/
- 24/7 protection: https://queue-it.com/product/24-7-protection/
- Cookie statement (hosting on queue-it.net or a custom domain; `QueueITAccepted` cookie): https://queue-it.com/cookie-statement-user
- Bots and abuse management: https://queue-it.com/developers/bots-abuse-management/
- REST APIs: https://queue-it.com/developers/rest-api/
- .NET connector (integration configuration): https://queue-it.com/developers/connectors/net-connector/

Trackers, alert services and communities

- StockWatch queue status and terms: https://stock-watch.co.uk/pokemon/queue-status , https://stock-watch.co.uk/terms
- Pokemon Hunter drop tracker: https://pokemonhunter.com/pokemon-center-drop-tracker
- TrackaLacker UK queue monitor (not readable automatically; search snippets only): https://www.trackalacker.com/uk/products/showcase/pokemon-center-queue-monitor , https://www.trackalacker.com/articles/news/pokemon-center-restocks
- Pokébeat drop alert: https://pokebeat.gumroad.com/l/pcda
- TCG Drop Radar archive, queue emails and guide: https://buttondown.com/tcgdropradar/archive/ , https://buttondown.com/tcgdropradar/archive/pokemon-center-queue-just-opened-delta-reign/ , https://buttondown.com/tcgdropradar/archive/pokemon-center-queue-is-live-right-now/ , https://tcgdropradar.com/blog/pokemon-center-restock-guide/
- Discord listings: https://discordbotlist.com/servers/galar-alerts/join , https://discord.com/servers/pbst-pokemon-tcg-buy-sell-trade-uk-1105475761948860496 , https://discord.com/servers/pokemart-uk-restock-alerts-1350554582258028644 , https://discordbotlist.com/servers/pokemonstockuk-1403310541174341813 , https://discord.com/servers/oaklabs-poke-alerts-1346464450697363598

Platforms

- Discord Channel Following: https://support.discord.com/hc/en-us/articles/360028384531
- Discord self-bots: https://support.discord.com/hc/articles/115002192352
- Discord privileged intents: https://docs.discord.com/developers/gateway/getting-started-with-privileged-intent-review
- X API pricing and billing: https://docs.x.com/x-api/getting-started/pricing , https://docs.x.com/x-api/fundamentals/post-cap
- Reddit API access in 2026 (secondary sources): https://www.activepieces.com/blog/reddit-api-access-in-2026-how-to-get-started , https://www.redditapis.com/reddit-responsible-builder-policy
- Cloudflare Email Routing and limits: https://developers.cloudflare.com/email-routing/ , https://developers.cloudflare.com/email-routing/limits/

iPhone web push

- Apple, sending web push notifications: https://developer.apple.com/documentation/usernotifications/sending-web-push-notifications-in-web-apps-and-browsers
- WebKit, Web Push for web apps on iOS and iPadOS: https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/
- WebKit bug 247128 (`Urgency: normal` rejected in 2022, closed as not a WebKit bug): https://bugs.webkit.org/show_bug.cgi?id=247128
- Knock APNs benchmark: https://knock.app/push-api-benchmarks/apns
- Apple forums, delivery speed and delays: https://developer.apple.com/forums/thread/825224 , https://developer.apple.com/forums/thread/762088

### What I could not verify

- The waiting-room vendor and the bot-protection vendors are community observations, not confirmed by Pokémon.
- Pokémon Center's Terms of Use wording: reading the site was off limits.
- Whether UK and US share one queue.
- TrackaLacker's pages: the site refuses automated reading, so its claims come from search snippets.
- Any third party's real detection speed. All of them are self-reported.
- Whether the X filtered stream is available on the cheapest X plan.
- Real end-to-end push delay on our iPhones. The nonprod test plan measures it.
