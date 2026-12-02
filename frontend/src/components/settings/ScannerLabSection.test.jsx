import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import { afterSyncText, AutorunPanel, CompareTable, deviceText, WrongList, HowConfirmedView, OcrCheckView, PictureFirstView, Report, ShadowView, SourceGroups, TraceSources } from './ScannerLabSection'
import { CorrectedNote, CorrectionBarView, CorrectionsProvider, DecidedWrong, MissesView, StripRow, correctionQuestion } from './ScannerLabMisses'

const report = {
  kind: 'synthetic',
  note: 'Synthetic photos: an upper bound.',
  created_at: '2026-11-04T04:10:00+00:00',
  duration_seconds: 912,
  host: { threads: 3, cpu_count: 6 },
  metrics: {
    n: 400, card_found_pct: 98.5, card_found_accurate_pct: 97.2, top1_pct: 93.5, top5_pct: 98, top20_pct: 99.5,
    number_exact_pct: 81.2, total_exact_pct: 84, decided_pct: 76.5, decided_right_pct: 99.3, decided_wrong: 2,
  },
  groups: { trap: { n: 50, top1: 90, top20: 99, decided: 60, decided_right: 100 } },
  timings_ms: { detect: { median: 60, p95: 90 }, total: { median: 480, p95: 900 } },
  memory: { extra_mb: 612.4, peak_rss_mb: 1100 },
  index: { count: 19800, build_seconds: 1500 },
  pass_bar: [
    { id: 'top20', label: 'Right printing in the top 20', value: 99.5, target: '>= 97%', ok: true },
    { id: 'p95', label: 'Time per photo, 95th percentile (ms)', value: 1700, target: '<= 1500 ms', ok: false },
    { id: 'ram', label: 'Extra memory (MB)', value: null, target: '<= 1536 MB', ok: null },
  ],
}

describe('Scanner lab report', () => {
  it('shows the metrics, the timings and the pass bar with passes, fails and unmeasured rows', () => {
    const html = renderToStaticMarkup(<Report report={report} title="Latest benchmark" />)
    expect(html).toContain('Latest benchmark')
    expect(html).toContain('93.5% / 98% / 99.5%')
    expect(html).toContain('Reprint traps')
    expect(html).toContain('480 ms')
    expect(html).toContain('passes')
    expect(html).toContain('fails')
    expect(html).toContain('not measured')
    expect(html).toContain('19,800 pictures')
  })

  it('shows what the Ollama path got when the report is from real scans', () => {
    const html = renderToStaticMarkup(
      <Report
        report={{ ...report, kind: 'labelled', ollama_today: { n: 120, decided_pct: 71, decided_right_pct: 88.2, in_candidates_pct: 80, top1_pct: 63 } }}
        title="Real scans"
      />,
    )
    expect(html).toContain('the 120 photos where it ran')
    expect(html).toContain('88.2%')
  })

  it('shows matcher and Ollama side by side with who was right where they disagreed', () => {
    const view = {
      n: 40, matcher: { decided_pct: 70, right_pct: 96.4 }, current: { decided_pct: 90, right_pct: 88.9 },
      both_decided: 24, differ: 5, differ_matcher_right: 3, differ_current_right: 1, differ_neither_right: 1,
    }
    const html = renderToStaticMarkup(
      <Report
        report={{
          ...report, kind: 'labelled',
          side_by_side: { rerun: view, recorded: view, disagreements: [{ matcher: 'Pikachu', ollama: 'Raichu', confirmed: 'Pikachu', right: 'matcher' }] },
        }}
        title="Real scans"
      />,
    )
    expect(html).toContain('scanner-lab-side-by-side')
    expect(html).toContain('as recorded at scan time')
    expect(html).toContain('3 / 1 / 1')
    expect(html).toContain('Matcher: Pikachu')
    expect(html).toContain('right: the matcher')
  })
})

describe('Scanner lab shadow section', () => {
  const data = {
    enabled: true,
    worker: { skipped: { index_not_built: 2 } },
    report: {
      compared: 58, skipped: {}, matcher_decided_pct: 64.3, median_ms: 812.4,
      agreement: { same: 30, different: 4, both_decided: 34, agree_pct: 88.2 },
      confirmed: {
        n: 41, matcher: { decided_pct: 61, right_pct: 96 }, current: { decided_pct: 93.2, right_pct: 87.5 },
        differ_matcher_right: 3, differ_current_right: 1, differ_neither_right: 0,
      },
      disagreements: [{ matcher: 'Mew', current: 'Mewtwo', confirmed: 'Mew', right: 'matcher' }],
    },
  }

  it('shows the comparison counts, the matcher time and the latest disagreements by card name', () => {
    const html = renderToStaticMarkup(<ShadowView data={data} />)
    expect(html).toContain('Scans compared')
    expect(html).toContain('88.2% (30 of 34)')
    expect(html).toContain('64.3%')
    expect(html).toContain('812.4 ms')
    expect(html).toContain('On the 41 scans you confirmed')
    expect(html).toContain('61% / 96%')
    expect(html).toContain('93.2% / 87.5%')
    expect(html).toContain('3 / 1 / 0')
    expect(html).toContain('Matcher: Mew')
    expect(html).toContain('Ollama: Mewtwo')
    expect(html).toContain('index not built (2)')
  })

  it('shows the typical camera frame and the card height read, new scans against older ones', () => {
    const camera = { verdict: 'sharp', new_scans: 12, older_scans: 30, frame_long_side: 3840, frame_common: [3840, 2160], crop_long_side: 1600, card_height_new: 1408, card_height_older: 880 }
    const html = renderToStaticMarkup(<ShadowView data={{ ...data, report: { ...data.report, camera } }} />)
    expect(html).toContain('Camera and reading detail')
    expect(html).toContain('3,840 × 2,160')
    expect(html).toContain('1,408 px')
    expect(html).toContain('older scans (30)')
    expect(html).toContain('880 px')
    expect(html).toContain('keeps real detail')
  })

  it('says plainly when the phone only sends 1080p frames, so the sharper crop cannot help', () => {
    const camera = { verdict: 'hd', new_scans: 9, older_scans: 30, frame_long_side: 1920, frame_common: [1920, 1080], crop_long_side: 1400, card_height_new: 867, card_height_older: 880 }
    const html = renderToStaticMarkup(<ShadowView data={{ ...data, report: { ...data.report, camera } }} />)
    expect(html).toContain('about 1080p')
    expect(html).toContain('cannot add detail')
  })

  it('says so when the server has shadow mode switched off', () => {
    const html = renderToStaticMarkup(<ShadowView data={{ ...data, enabled: false }} />)
    expect(html).toContain('switched off on this server')
  })
})

describe('Scanner lab option comparison', () => {
  it('lists every option set with its numbers, marks the kept one and says which index a skipped one needs', () => {
    const html = renderToStaticMarkup(
      <CompareTable
        title="Option comparison: real scans"
        report={{
          kind: 'compare-labelled', n: 132, created_at: '2026-11-05T02:00:00+00:00', duration_seconds: 1500, winner: 'names+art',
          rows: [
            { label: 'baseline', status: 'ok', top1: 46.2, top20: 72, number_exact: 37.9, decided: 40.9, decided_wrong: 0, p95_ms: 540 },
            { label: 'names+art', status: 'ok', top1: 70, top20: 97.7, number_exact: 38, decided: 55, decided_wrong: 0, p95_ms: 900 },
            { label: 'names+base', status: 'skipped', missing_indexes: ['dinov2-base'] },
          ],
        }}
      />,
    )
    expect(html).toContain('Picture only')
    expect(html).toContain('97.7%')
    expect(html).toContain('kept: Name search + artwork')
    expect(html).toContain('needs the dinov2-base index')
  })
})

describe('Scanner lab misses view', () => {
  const data = {
    available: true, created_at: '2026-11-05T02:10:00+00:00', scans: 132, misses: 2, options: 'names', total: 2, offset: 0,
    tags: { generic: 'Generic card (Basic Energy, common Trainer)', glare: 'Sleeve or top-loader glare', other: 'No clear cause' },
    counts: { generic: 1, glare: 1 },
    items: [
      {
        key: 'a', kind: 'not_in_top20', rank: null, tags: ['generic', 'glare'], decided_wrong: false,
        truth: { name: 'Grass Energy', number: '1', set: 'Base', image: 'https://img/x.png', tcg_card_id: 'base1-1' },
        top3: [{ tcg_card_id: 'sv1-257', name: 'Grass Energy', number: '257', similarity: 0.71, image: 'https://img/y.png' }],
        ocr: { name: 'Grass Energy', number: null, total: null, lines: ['HP 70'] }, photo: 'data:image/jpeg;base64,AA==', card: 'data:image/jpeg;base64,AA==',
      },
    ],
  }

  it('shows the count per cause, the pictures, the top picks and what OCR read', () => {
    const html = renderToStaticMarkup(<MissesView data={data} tag={null} onTag={() => {}} onMore={() => {}} />)
    expect(html).toContain('2 of 132 confirmed real scans')
    expect(html).toContain('Generic card (Basic Energy, common Trainer) (1)')
    expect(html).toContain('Sleeve or top-loader glare (1)')
    expect(html).not.toContain('No clear cause (')
    expect(html).toContain('not in the top 20')
    expect(html).toContain('Matcher pick 1: Grass Energy')
    expect(html).toContain('Read: name “Grass Energy”')
  })

  it('makes each picture tappable (full size opens in a viewer) and says what the rotation measurement found', () => {
    const withRotation = { ...data, items: [{ ...data.items[0], rotation: { upright: 0.62, turned: 0.31, margin: -0.31, rotated: false }, orientation: { by: 'default' }, text_input: { source: 'full_photo', width: 1008, height: 1408 } }] }
    const html = renderToStaticMarkup(<MissesView data={withRotation} tag={null} onTag={() => {}} onMore={() => {}} />)
    expect(html).toContain('data-testid="miss-open"')
    expect(html).toContain('Open Flat card the matcher used at full size')
    expect(html).toContain('Measured against the confirmed card: upright')
    expect(html).toContain('upright by default')
  })
})

describe('Picture match first counts', () => {
  const counts = { days: 7, decided: 31, ollama: 12, inbox: 4, decided_confirmed: 20, picked_different: 1, error_pct: 5 }

  it('shows the four counts for the last 7 days and the real-world error rate', () => {
    const html = renderToStaticMarkup(<PictureFirstView data={{ enabled: true, counts }} />)
    expect(html).toContain('Last 7 days')
    expect(html).toMatch(/Decided by picture<\/span><span[^>]*>31/)
    expect(html).toMatch(/Sent to Ollama<\/span><span[^>]*>12/)
    expect(html).toMatch(/while the scanner was unreachable<\/span><span[^>]*>4/)
    expect(html).toContain('1 of 20 confirmed (5%)')
  })

  it('shows the unsure picks line only when there are some, or when Matcher only is on', () => {
    const none = renderToStaticMarkup(<PictureFirstView data={{ enabled: true, counts: { ...counts, forced_shown: 0, forced_kept: 0 } }} />)
    expect(none).not.toContain('Unsure picks shown')
    const some = renderToStaticMarkup(<PictureFirstView data={{ enabled: true, counts: { ...counts, forced_shown: 9, forced_kept: 6 } }} />)
    expect(some).toContain('Unsure picks shown')
    expect(some).toContain('9 · kept as proposed: 6')
    const only = renderToStaticMarkup(<PictureFirstView data={{ enabled: true, matcher_only: true, counts }} />)
    expect(only).toContain('0 · kept as proposed: 0')
  })

  it('says when it is off and copes with nothing confirmed yet', () => {
    const html = renderToStaticMarkup(<PictureFirstView data={{ enabled: false, counts: { ...counts, decided_confirmed: 0, picked_different: 0, error_pct: null } }} />)
    expect(html).toContain('Off.')
    expect(html).toContain('0 of 0 confirmed')
  })
})

describe('How confirmed cards were chosen', () => {
  it('lists every way a card was confirmed and how many needed the search box', () => {
    const data = {
      total: 10,
      manual: 3,
      manual_pct: 30,
      counts: { scanner_decision: 4, matcher_candidate: 1, ollama_candidate: 2, manual_search: 2, manual_no_result: 1 },
    }
    const html = renderToStaticMarkup(<HowConfirmedView data={data} />)
    expect(html).toContain('How the 10 confirmed cards were chosen')
    expect(html).toContain('Found by search (no scanner offered it)')
    expect(html).toContain('Found by search (scan had no result)')
    expect(html).toContain('3 (30%) needed the search box')
    expect(renderToStaticMarkup(<HowConfirmedView data={{ total: 0, counts: {} }} />)).toBe('')
  })
})

describe('Scanner lab OCR views', () => {
  it('shows what each region read, with text and confidence, and says when nothing was read', () => {
    const read = { label: 'number-left-tight', variant: 'plain', zoom: 2, flipped: false, image: 'data:image/jpeg;base64,AA', lines: [{ text: 'SVI EN 018/091', score: 0.93 }] }
    const empty = { label: 'bottom-band', variant: 'clahe', zoom: 2.5, flipped: true, image: null, lines: [] }
    const html = renderToStaticMarkup(<ul><StripRow strip={read} /><StripRow strip={empty} /></ul>)
    expect(html).toContain('number left tight')
    expect(html).toContain('93%')
    expect(html).toContain('SVI EN 018/091')
    expect(html).toContain('Nothing read.')
    expect(html).toContain('card turned')
    expect(html).toContain('local contrast')
  })

  it('splits the OCR check by stored resolution, old way against new, and lists the failures', () => {
    const row = (name, number) => ({ n: 40, name_pct: name, number_pct: number, total_pct: 70, set_code_pct: 50, seconds_p95: 0.9 })
    const html = renderToStaticMarkup(
      <OcrCheckView
        report={{
          traces: 139, skipped: 2, created_at: '2026-11-05T01:00:00+00:00', duration_seconds: 300,
          by_resolution: {
            1024: { fixed: row(40, 30), detect: row(80, 70), 'variant:clahe': row(60, 50) },
            full: { fixed: row(45, 35), detect: row(85, 75) },
          },
          failures: [{ trace: 't.json', resolution: '1024', height: 880, truth: { name: 'Lapras', number: '017', total: '128' }, read: { name: null, number: '017', total: '128' }, lines: ['30C | 017/128'] }],
        }}
      />,
    )
    expect(html).toContain('Older scans: 1024 px crop')
    expect(html).toContain('Newer scans: full resolution')
    expect(html).toContain('Fixed strips (old way)')
    expect(html).toContain('Find and read (new way)')
    expect(html).toContain('Band: local contrast')
    expect(html).toContain('900 ms')
    expect(html).toContain('Lapras #017/128')
    expect(html).toContain('30C | 017/128')
  })
})

describe('Scanner lab matcher version 6 views', () => {
  const group = { n: 120, top1: 70, top20: 96.7, decided: 68.3, decided_right: 100, decided_wrong: 0 }

  it('splits the real-photo report by scan time and says plainly when there are no new scans', () => {
    const base = { ...report, kind: 'labelled' }
    const both = renderToStaticMarkup(<Report report={{ ...base, by_scan_time: { tuning: group, new: { ...group, n: 30 } } }} title="Real scans" />)
    expect(both).toContain('Used for tuning')
    expect(both).toContain('New scans, not used for tuning')
    expect(both).not.toContain('No new scans yet')
    const none = renderToStaticMarkup(<Report report={{ ...base, by_scan_time: { tuning: group, new: null } }} title="Real scans" />)
    expect(none).toContain('No new scans yet')
  })

  it('counts the right first picks that were not decided, by reason, and says how many scans Ollama ran on', () => {
    const undecided = { all: { scans: 30, first_right: 30, undecided: 10, reasons: [{ reason: 'rules_choice_not_close_in_picture', n: 7 }, { reason: 'odd_new_reason', n: 3 }] } }
    const html = renderToStaticMarkup(
      <Report
        report={{ ...report, kind: 'labelled', undecided_first_right: undecided, ollama_today: { n: 120, not_run: 20, decided_pct: 15, decided_right_pct: 88, in_candidates_pct: 80, top1_pct: 63 } }}
        title="Real scans"
      />,
    )
    expect(html).toContain('10 of 30 scans with the right first pick')
    expect(html).toContain('its picture is not close enough')
    expect(html).toContain('odd new reason')
    expect(html).toContain('on the 120 photos where it ran')
    expect(html).toContain('20 more were decided by the picture first')
  })

  it('shows the scans where the card was not found, and what each reading step rescues', () => {
    const fallback = { scans: 10, by_kind: { full_photo: null, guide_crop: { ...group, n: 10, decided: 0, decided_right: null } }, found_on_photo: group }
    const html = renderToStaticMarkup(<Report report={{ ...report, kind: 'labelled', fallback }} title="Real scans" />)
    expect(html).toContain('not found (10 scans)')
    expect(html).toContain('Read from the guide frame')
    const steps = {
      all: {
        scans: 100, never_number: 12, never_name: 5,
        number: [{ step: 'bottom-band / binary', label: 'bottom-band', variant: 'binary', run: 20, first_right: 3, mean_ms: 310, total_seconds: 6.2 }],
        name: [{ step: 'name-line / plain', label: 'name-line', variant: 'plain', run: 100, first_right: 90, mean_ms: 120, total_seconds: 12 }],
      },
    }
    const check = renderToStaticMarkup(<OcrCheckView report={{ traces: 100, skipped: 0, by_resolution: {}, steps }} />)
    expect(check).toContain('What each reading step rescues')
    expect(check).toContain('Number: whole bottom band · black and white')
    expect(check).toContain('Never right')
    expect(check).toContain('310 ms')
  })

  it('names the faster reading option', () => {
    const html = renderToStaticMarkup(
      <CompareTable report={{ kind: 'compare-labelled', n: 139, created_at: '2026-11-06T01:00:00+00:00', duration_seconds: 100, winner: null, rows: [{ label: 'names+art+fastread', status: 'skipped', missing_indexes: ['x'] }] }} title="Compare" />,
    )
    expect(html).toContain('faster reading')
  })
})

describe('Scanner lab version 7', () => {
  const never = {
    full: {
      scans: 105, sets: [{ set: 'PBL', scans: 20, wrong: 15 }],
      buckets: [
        { key: 'no_text', label: 'No text read anywhere in the bottom area', n: 1, examples: [{ trace: 't1', name: 'Mon', set: 'PBL', truth: { number: '018', total: '091' }, read: { number: null, total: null }, lines: [] }] },
        { key: 'no_number_shape', label: 'Text read, but nothing shaped like a number', n: 2, examples: [{ trace: 't2', name: 'Mew', set: 'CRI', truth: { number: '007', total: '100' }, read: { number: null, total: null }, lines: ['SVI EN', 'Illus. A'] }] },
        { key: 'wrong_number', label: 'A number read that is not the confirmed card’s', n: 0, examples: [] },
        { key: 'total_differs', label: 'The right number, but a different total than the catalogue prints', n: 0, examples: [] },
      ],
    },
  }

  it('shows why the number was never right', () => {
    const html = renderToStaticMarkup(
      <OcrCheckView report={{ traces: 105, skipped: 0, by_resolution: { full: { 'source:sharp': { n: 105, name_pct: 90.5, number_pct: 59, total_pct: 52.4, set_code_pct: 6.7 }, 'source:shrunk': { n: 105, name_pct: 88, number_pct: 70, total_pct: 65, set_code_pct: 8 } } }, never_right: never }} />,
    )
    expect(html).toContain('Text read, but nothing shaped like a number: <span class="tabular-nums">2</span>')
    expect(html).toContain('confirmed 007/100 · read no number · text: SVI EN | Illus. A')
    expect(html).toContain('PBL 15 of 20')
  })

  it('opens the decided-wrong list from the picture-first figure and puts that filter first in Misses', () => {
    const picture = { enabled: true, counts: { days: 30, decided: 10, ollama: 2, inbox: 0, picked_different: 1, decided_confirmed: 9, error_pct: 11.1 } }
    const html = renderToStaticMarkup(<PictureFirstView data={picture} onOpenDecidedWrong={() => {}} />)
    expect(html).toContain('scanner-lab-pf-different-open')
    expect(renderToStaticMarkup(<PictureFirstView data={picture} />)).not.toContain('scanner-lab-pf-different-open')
    const wrong = {
      key: 'w', kind: 'decided_wrong', rank: 1, tags: ['decided_wrong', 'holo'], decided_wrong: true, mechanism: 'number_and_picture',
      truth: { name: 'Mon', number: '7', printed_total: 91, set: 'Set A', similarity: 0.9, tcg_card_id: 'a-7' },
      decided_card: { tcg_card_id: 'b-7', name: 'Mon', number: '7', printed_total: 91, set: 'Set B', similarity: 0.83, rank: 2, lead: 0.07 },
      top3: [], ocr: { name: 'Mon', number: '7', total: '91', lines: [] }, photo: null, card: null,
    }
    const view = renderToStaticMarkup(
      <MissesView
        data={{ available: true, created_at: '2026-11-10T01:00:00+00:00', scans: 276, misses: 16, decided_wrong: 1, options: 'x', total: 1, offset: 0, tags: { decided_wrong: 'Decided wrong', holo: 'Holo' }, counts: { decided_wrong: 1, holo: 1 }, items: [wrong] }}
        tag="decided_wrong" onTag={() => {}} onMore={() => {}}
      />,
    )
    expect(view.indexOf('Decided wrong (1)')).toBeLessThan(view.indexOf('All (16)'))
    expect(view).toContain('the number fit several printings and the picture picked one')
    expect(view).toContain('Decided: Mon · Set B · #7/91 · picture 0.83 · ranked 2')
    expect(view).toContain('Confirmed: Mon · Set A · #7/91 · picture 0.9 · ranked 1')
    expect(view).toContain('Read: number 7/91')
  })

  it('shows the zero count of decided wrong scans and the new fallback row', () => {
    const view = renderToStaticMarkup(
      <MissesView data={{ available: true, created_at: '2026-11-10T01:00:00+00:00', scans: 5, misses: 0, decided_wrong: 0, total: 0, offset: 0, tags: { decided_wrong: 'Decided wrong' }, counts: {}, items: [] }} tag={null} onTag={() => {}} onMore={() => {}} />,
    )
    expect(view).toContain('Decided wrong (0)')
    const fallback = { scans: 4, by_kind: { review_photo: { n: 2, top1: 100, top20: 100, decided: 50, decided_right: 100 }, full_photo: null, guide_crop: { n: 2, top1: 50, top20: 100, decided: 0, decided_right: null } }, found_on_photo: null }
    expect(renderToStaticMarkup(<Report report={{ ...report, kind: 'labelled', fallback }} title="Real scans" />)).toContain('Found on the whole review photo')
  })

  it('names the finder options', () => {
    const html = renderToStaticMarkup(
      <CompareTable report={{ kind: 'compare-labelled', n: 139, created_at: '2026-11-06T01:00:00+00:00', duration_seconds: 100, winner: null, rows: [{ label: 'names+fastread+corners+wholepic', status: 'skipped', missing_indexes: ['x'] }] }} title="Compare" />,
    )
    expect(html).toContain('self-doubting card finder')
    expect(html).toContain('whole picture when corners are refused')
  })

  it('shows the corners check in plain words, and the measurements on a Corners off miss', () => {
    const group = { scans: 276, no_quad: 15, spoiled: 40, whole_better: 22, spoiled_no_number: 25, no_number_all: 90, refused_now: 38, refused_among_spoiled: 35, coverage: { min: 0.2, median: 0.4, max: 0.5 }, ratio_error: { min: 0, median: 0.02, max: 0.1 }, angle_deviation: { min: 0, median: 3, max: 20 }, coverage_of_the_rest: { min: 0.5, median: 0.8, max: 0.95 }, mean_gain: 0.12 }
    const corners = { margin: 0.05, all: group, tuning: { ...group, scans: 139, spoiled: 10 }, new: { ...group, scans: 137, spoiled: 30 }, sets: [{ set: 'Black Bolt', scans: 64, spoiled: 20, spoiled_no_number: 15 }], refused_reasons: { too_small: 30, sideways: 8 } }
    const html = renderToStaticMarkup(<Report report={{ ...report, kind: 'labelled', corners_check: corners }} title="Real scans" />)
    expect(html).toContain('Which cut-out is closer to the catalogue picture? (276 scans)')
    expect(html).not.toContain('spoil')
    expect(html).toContain('the guide frame was closer by at least 0.05')
    expect(html).toContain('In that group the number was not read in 63% of the scans (25 of 40); across all 261 scans with a card found it was not read in 34% (90).')
    expect(html).toContain('That is higher than for all scans.')
    expect(html).toContain('Black Bolt 20 of 64')
    expect(html).toContain('30 too small a part of the picture')
    expect(renderToStaticMarkup(<Report report={{ ...report, kind: 'labelled', corners_check: null }} title="Real scans" />)).not.toContain('Which cut-out is closer')
    const item = {
      key: 'c', kind: 'not_top1', rank: 3, tags: ['corners_off'], truth: { name: 'Slowpoke', number: '29', set: 'Pitch Black', tcg_card_id: 'x-29' }, top3: [],
      ocr: { lines: [] }, photo: null, card: null, corners: { quad: 0.41, guide: 0.77, whole: 0.8, coverage: 0.4, ratio_error: 0.01, angle_deviation: 2, refused: 'too_small' },
    }
    const view = renderToStaticMarkup(<MissesView data={{ available: true, created_at: '2026-11-10T01:00:00+00:00', scans: 5, misses: 1, total: 1, offset: 0, tags: { corners_off: 'Corners off' }, counts: { corners_off: 1 }, items: [item] }} tag={null} onTag={() => {}} onMore={() => {}} />)
    expect(view).toContain('Corners off')
    expect(view).toContain('finder’s quad 0.41, guide frame 0.77, whole picture 0.8')
    expect(view).toContain('covers 40% of the picture')
    expect(view).toContain('refuses it (too small)')
  })
})

describe('Scanner lab version 9', () => {
  it('says the corners group does not predict missed numbers when the rates match', () => {
    const group = { scans: 276, no_quad: 15, spoiled: 117, whole_better: 48, spoiled_no_number: 41, no_number_all: 91, refused_now: 0, refused_among_spoiled: 0, coverage: null, ratio_error: null, angle_deviation: null, coverage_of_the_rest: null, mean_gain: 0.1 }
    const html = renderToStaticMarkup(<Report report={{ ...report, kind: 'labelled', corners_check: { margin: 0.05, all: group, sets: [], refused_reasons: {} } }} title="Real scans" />)
    expect(html).toContain('In that group the number was not read in 35% of the scans (41 of 117)')
    expect(html).toContain('about the same, so this group does not predict a missed number')
  })

  it('shows sharpness per set where the number was read and where it was not, in plain words', () => {
    const block = (set, readSharp, missedSharp) => ({
      set, scans: 66, read: { n: 32, sharpness: readSharp, brightness: 120, blown_pct: 0.4 }, missed: { n: 34, sharpness: missedSharp, brightness: 90, blown_pct: 0.2 },
      missed_low_light_or_blur_pct: 70, read_low_light_or_blur_pct: 12,
    })
    const capture = { full: { ...block(undefined, 60, 25), scans: 105, sets: [block('Black Bolt', 41, 18)], thresholds: { brightness: 85, sharpness: 30 } } }
    const never = { full: { scans: 105, sets: [], buckets: [] } }
    const html = renderToStaticMarkup(<OcrCheckView report={{ traces: 105, skipped: 0, by_resolution: {}, never_right: never, capture, wholeread: { full: { tried: 40, rescued: 12 } } }} />)
    expect(html).toContain('Black Bolt: typical sharpness 41 where the number was read (32 scans), 18 where it was not (34)')
    expect(html).toContain('70% of its 34 misses are low light or blur')
    expect(html).toContain('brightness under 85 or sharpness under 30')
    expect(html).toContain('tried on 40 scans, completed the number on 12')
  })

  it('names the new options', () => {
    const html = renderToStaticMarkup(
      <CompareTable report={{ kind: 'compare-labelled', n: 139, created_at: '2026-11-06T01:00:00+00:00', duration_seconds: 100, winner: null, rows: [{ label: 'names+corners+wholepic+wholeread+wholestrict', status: 'skipped', missing_indexes: ['x'] }] }} title="Compare" />,
    )
    expect(html).toContain('second read of the whole picture')
    expect(html).toContain('stricter rules for a number read only from the whole picture')
  })
})

describe('Scans from prod', () => {
  it('says in plain words whether prod is readable, and what it holds', () => {
    const ok = renderToStaticMarkup(<TraceSources sources={[{ label: 'prod', readable: true, reason: null, scans: 120, confirmed: 80, newest: '2026-11-12' }]} />)
    expect(ok).toContain('readable')
    expect(ok).toContain('120 scans, 80 confirmed')
    expect(ok).toContain('newest from 2026-11-12')
    const bad = renderToStaticMarkup(<TraceSources sources={[{ label: 'prod', readable: false, reason: 'no permission to read it', scans: 0, confirmed: 0, newest: null }]} />)
    expect(bad).toContain('not readable: no permission to read it')
    expect(renderToStaticMarkup(<TraceSources sources={[]} />)).toBe('')
  })

  it('shows the tuning and the held-back group apart, with trainer counts and no names', () => {
    const groups = {
      local: { n: 5, label: 'From this server' },
      prod_tuning: { n: 70, trainers: 4, label: 'From prod: for tuning', top1: 80, top20: 90, decided: 60, decided_right: 98, decided_wrong: 1 },
      prod_held_back: { n: 30, trainers: 3, label: 'From prod: held back', top1: 70, top20: 85, decided: 50, decided_right: 97, decided_wrong: 1 },
    }
    const html = renderToStaticMarkup(<SourceGroups groups={groups} note="Held-back scans are left out." />)
    expect(html).toContain('From prod: for tuning')
    expect(html).toContain('From prod: held back')
    expect(html).toContain('Held-back scans are left out.')
    expect(renderToStaticMarkup(<SourceGroups groups={{ local: groups.local }} />)).toBe('')
  })

  it('adds a held-back row under the option comparison', () => {
    const rows = [{ label: 'baseline', status: 'ok', n: 10, top1: 80, top5: 90, top20: 95, number_exact: 70, decided: 60, decided_right: 99, decided_wrong: 0, p95_ms: 200 }]
    const html = renderToStaticMarkup(
      <CompareTable
        title="Option comparison"
        report={{ kind: 'compare-labelled', n: 10, rows, winner: 'baseline', held_back: { ...rows[0], n: 5 }, held_back_note: 'Held back scans were left out of the pick.', groups: { prod_held_back: { label: 'From prod: held back', scans: 5, trainers: 2 } } }}
      />,
    )
    expect(html).toContain('scanner-lab-held-back-row')
    expect(html).toContain('Held back scans were left out of the pick.')
    expect(html).toContain('2 trainers')
  })
})

describe('Wrong decisions of a comparison row', () => {
  const item = {
    key: 'k1', mechanism: 'number_and_picture', rank: 3, reasons: ['number_and_picture', 'number_from_whole_picture', 'total_not_read'],
    decided_card: { tcg_card_id: 'a-1', name: 'Comfey', number: '077', printed_total: 128, set: 'Set A', similarity: 0.7, rank: 1, lead: 0.1 },
    truth: { name: 'Kommo-o', number: '143', printed_total: 128, set: 'Set A', similarity: 0.44 },
    ocr: { number: '077', total: '128', name: null, number_source: 'whole_picture', number_confidence: 0.9 },
  }

  it('shows where the number came from and what stood behind the decision', () => {
    const html = renderToStaticMarkup(<DecidedWrong item={item} />)
    expect(html).toContain('only the second read of the whole picture')
    expect(html).toContain('90% confidence')
    expect(html).toContain('number from the whole picture only')
    expect(html).toContain('total not read')
  })

  it('lists the scans of a row, and says so plainly when the details were not kept', () => {
    const row = { label: 'names+wholeread', status: 'ok', decided_wrong: 1, wrong_scans: [item] }
    expect(renderToStaticMarkup(<WrongList row={row} />)).toContain('Comfey')
    expect(renderToStaticMarkup(<WrongList row={{ ...row, wrong_scans: undefined }} />)).toContain('did not keep the details')
  })

  it('makes only a non-zero Wrong figure a button', () => {
    const rows = [
      { label: 'baseline', status: 'ok', top1: 1, top20: 1, number_exact: 1, decided: 1, decided_wrong: 0, p95_ms: 1 },
      { label: 'names', status: 'ok', top1: 1, top20: 1, number_exact: 1, decided: 1, decided_wrong: 2, p95_ms: 1, wrong_scans: [item] },
    ]
    const html = renderToStaticMarkup(<CompareTable title="t" report={{ kind: 'compare-labelled', n: 1, rows, winner: null }} />)
    expect(html.match(/scanner-lab-row-wrong-open/g)).toHaveLength(1)
  })
})

describe('Scanner lab matcher version 12 test rows', () => {
  const kept = 'names+number+text+art+tta+fastread+numberonce+corners+wholepic+wholeread+wholestrict'
  const rows = [
    { label: kept, status: 'ok', n: 280, top1: 60, top5: 80, top20: 99.6, number_exact: 60.1, name_read: 71.4, number_ms_mean: 812.3, decided: 72.1, decided_wrong: 0, p95_ms: 1420 },
    { label: `${kept}+widefirst+topname`, status: 'ok', n: 280, top1: 60, top5: 80, top20: 99.6, number_exact: 61, name_read: 80.2, number_ms_mean: 540.8, decided: 73, decided_wrong: 0, p95_ms: 1300 },
    { label: 'baseline', status: 'ok', n: 280, top1: 40, top5: 60, top20: 70, number_exact: 10, decided: 5, decided_wrong: 0, p95_ms: 300 },
  ]

  it('shows the name-read rate and the mean number time, and names the new options', () => {
    const html = renderToStaticMarkup(<CompareTable title="t" report={{ kind: 'compare-labelled', n: 280, rows, winner: null }} />)
    expect(html).toContain('>Name<')
    expect(html).toContain('Number time')
    expect(html).toContain('71.4%')
    expect(html).toContain('812.3 ms')
    expect(html).toContain('540.8')
    expect(html).toContain('wide bottom read first (test) + name from the top band (test)')
    expect(html).toContain('–') // a row from an older report has no name or number time
  })

  it('shows where each set first reads its number in the OCR check', () => {
    const row = { tight: 5, bottom_band: 1, narrow_wide: 0, bottom_wide: 9, never: 2 }
    const check = renderToStaticMarkup(<OcrCheckView report={{ traces: 100, skipped: 0, by_resolution: {}, steps: {}, number_by_set: { all: { scans: 17, ...row }, min_scans: 3, sets: [{ set: '30C', scans: 17, ...row }] } }} />)
    expect(check).toContain('scanner-lab-number-by-set')
    expect(check).toContain('30C (17): 5 tight · 1 bottom band · 0 wide strips · 9 whole bottom · 2 never')
  })
})

describe('Correcting a confirmed card', () => {
  const item = {
    key: 'job3-item4-abc', source: 'local', mechanism: 'number_and_picture', rank: 2,
    decided_card: { tcg_card_id: 'me2-32', name: 'N’s Darumaka', number: '032', printed_total: 217, set: 'Ascended Heroes' },
    truth: { tcg_card_id: 'sv9-26', name: 'N’s Darumaka', number: '026', printed_total: 159, set: 'Journey Together' },
    ocr: {},
  }

  it('words the question with the old and the decided card (name, set, number)', () => {
    expect(correctionQuestion(item.truth, item.decided_card)).toBe(
      'Change the confirmed card from N’s Darumaka · Journey Together #026/159 to N’s Darumaka · Ascended Heroes #032/217?',
    )
    const html = renderToStaticMarkup(<CorrectionBarView item={item} mode="confirm" target={item.decided_card} />)
    expect(html).toContain('Journey Together #026/159')
    expect(html).toContain('Ascended Heroes #032/217')
  })

  it('offers both buttons on a wrong decision and only "Pick the right card" on other misses', () => {
    const wrong = renderToStaticMarkup(<CorrectionBarView item={item} />)
    expect(wrong).toContain('The scanner was right')
    expect(wrong).toContain('Pick the right card')
    const other = renderToStaticMarkup(<CorrectionBarView item={{ ...item, decided_card: null }} />)
    expect(other).not.toContain('The scanner was right')
    expect(other).toContain('Pick the right card')
  })

  it('shows no button for a scan of a read-only source', () => {
    expect(renderToStaticMarkup(<CorrectionBarView item={{ ...item, source: 'prod' }} />)).toBe('')
  })

  it('shows who corrected it, with Undo', () => {
    const html = renderToStaticMarkup(<CorrectionBarView item={item} correction={{ by_username: 'oak', from: 'sv9-26', to: 'me2-32' }} />)
    expect(html).toContain('Corrected by oak')
    expect(html).toContain('Undo')
    expect(html).not.toContain('The scanner was right')
  })

  it('puts the bar on every decided-wrong entry of a comparison row and in Misses once the lab provides corrections', () => {
    const queryClient = new QueryClient()
    const row = { label: 'names+wholeread', status: 'ok', decided_wrong: 1, wrong_scans: [item] }
    const html = renderToStaticMarkup(<QueryClientProvider client={queryClient}><CorrectionsProvider><WrongList row={row} /></CorrectionsProvider></QueryClientProvider>)
    expect(html).toContain('The scanner was right')
    const misses = renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <CorrectionsProvider>
          <MissesView data={{ available: true, created_at: '2026-11-10T01:00:00+00:00', scans: 5, misses: 1, decided_wrong: 1, total: 1, offset: 0, tags: { decided_wrong: 'Decided wrong' }, counts: { decided_wrong: 1 }, items: [{ ...item, kind: 'decided_wrong', decided_wrong: true, tags: ['decided_wrong'], top3: [] }] }} tag={null} onTag={() => {}} onMore={() => {}} />
        </CorrectionsProvider>
      </QueryClientProvider>,
    )
    expect(misses).toContain('The scanner was right')
    expect(misses).toContain('Pick the right card')
  })

  it('says how many corrected labels the benchmarks use', () => {
    expect(renderToStaticMarkup(<CorrectedNote count={1} />)).toContain('1 confirmed card corrected by an admin')
    expect(renderToStaticMarkup(<CorrectedNote count={3} />)).toContain('3 confirmed cards corrected by an admin')
    expect(renderToStaticMarkup(<CorrectedNote count={0} />)).toBe('')
  })
})

describe('Scanner lab: Tuned / New / Held back columns', () => {
  const ok = (label, groups) => ({ label, status: 'ok', n: 280, top1: 98, top5: 99, top20: 99.6, number_exact: 80, name_read: 90, number_ms_mean: 100, decided: 72.1, decided_right: 100, decided_wrong: 0, p95_ms: 1400, eval_groups: groups })
  const groups = {
    tuned: { n: 200, decided: 150, wrong: 0 },
    new: { n: 40, decided: 20, wrong: 0 },
    held_back: { n: 40, decided: 10, wrong: 1 },
  }
  const render = rows => renderToStaticMarkup(<CompareTable report={{ kind: 'compare-labelled', n: 280, created_at: '2026-11-18T01:00:00+00:00', duration_seconds: 100, winner: null, rows }} title="Compare" />)

  it('shows decided and wrong apart for the tuned, new and held-back groups', () => {
    const html = render([ok('names+topname', groups)])
    expect(html).toContain('data-testid="scanner-lab-group-head-tuned"')
    expect(html).toContain('data-testid="scanner-lab-group-head-new"')
    expect(html).toContain('data-testid="scanner-lab-group-head-held_back"')
    expect(html).toContain('75% · ')
    expect(html).toContain('50% · ')
    expect(html).toContain('25% · ')
    expect(html).toContain('text-red-500">1 wrong')
    expect(html).toContain('(200)')
  })

  it('shows a dash for a group with no scans', () => {
    const html = render([ok('names', { tuned: groups.tuned, new: { n: 0, decided: 0, wrong: 0 }, held_back: null })])
    expect(html.match(/scanner-lab-group-(new|held_back)"[^>]*>–/g)).toHaveLength(2)
  })

  it('explains the three groups', () => {
    const html = render([ok('names', groups)])
    expect(html).toContain('never used for tuning')
    expect(html).not.toContain('cross-fitted')
  })
})

describe('deviceText', () => {
  it('names the GPU with the warm-up time', () => {
    expect(deviceText({ loaded: true, device: 'cuda', label: 'GPU (Quadro P620)', warm_ms: 812 })).toBe('GPU (Quadro P620) · warm-up 812 ms')
  })
  it('shows why it fell back to the CPU', () => {
    expect(deviceText({ loaded: true, device: 'cpu', label: 'CPU', reason: 'CUDA failed: out of memory' })).toBe('CPU (CUDA failed: out of memory)')
  })
  it('shows warm or unloaded, and how many GPU runs fell back to the CPU', () => {
    expect(deviceText({ loaded: true, device: 'cuda', label: 'GPU (Quadro P620)', state: 'warm', gpu_failures: 2 })).toBe('GPU (Quadro P620) · warm · 2 GPU runs rerun on the CPU')
    expect(deviceText({ loaded: true, device: 'cuda', label: 'GPU (Quadro P620)', state: 'unloaded', unloaded_at: '2026-11-19T14:32:05+00:00' })).toBe('GPU (Quadro P620) · unloaded (idle since 14:32 UTC)')
  })
  it('says so before the model is loaded', () => {
    expect(deviceText({ loaded: false })).toBe('not loaded yet')
  })
})

describe('AutorunPanel', () => {
  const render = info => renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}><AutorunPanel info={info} onChanged={() => {}} jobRunning={false} /></QueryClientProvider>,
  )

  it('is hidden where the autorun does not exist (prod)', () => {
    expect(render({ available: false })).toBe('')
    expect(render(undefined)).toBe('')
  })

  it('shows the switch, the button, what runs now and the last run with each step and the rows run with reasons', () => {
    const html = render({
      available: true, enabled: true, state: { running: true, trigger: 'deploy', step: 'calibrate' },
      log: {
        trigger: 'deploy', started_at: '2026-11-19T22:00:00+00:00', finished_at: '2026-11-19T23:00:00+00:00',
        steps: [
          { step: 'calibrate', started_at: 'a', seconds: 120, error: 'Only 40 confirmed scans' },
          { step: 'compare-labelled', started_at: 'b', seconds: 3600, error: null, rows: [{ label: 'baseline', why: 'new' }, { label: 'names', why: 'reference' }] },
        ],
      },
    })
    expect(html).toContain('scanner-lab-autorun-switch')
    expect(html).toContain('Run all tests now')
    expect(html).toContain('Calibrate custom model')
    expect(html).toContain('failed: Only 40 confirmed scans')
    expect(html).toContain('2 rows ran')
    expect(html).toContain('(new)')
  })

  it('tags a compare row with why it ran', () => {
    const rows = [{ label: 'names', status: 'ok', n: 10, decided: 50, decided_wrong: 0, reference: false, why: 'changed' }]
    const html = renderToStaticMarkup(<CompareTable report={{ rows, not_run: [], previous_rows: [], created_at: '2026-11-19T22:00:00+00:00' }} title="t" order={['names']} />)
    expect(html).toContain('ran: changed')
  })
})

describe('Updated after the last card sync', () => {
  it('says what was updated and how many pictures were added', () => {
    const text = afterSyncText({
      at: '2026-11-20T03:10:00+00:00', added: 42, error: null,
      steps: [
        { index: 'custom-f718bb84', added: 10, error: null }, { index: 'custom-f718bb84-art', added: 10, error: null },
        { index: 'dinov2-small', added: 11, error: null }, { index: 'dinov2-small-art', added: 11, error: null },
      ],
    })
    expect(text).toContain('Updated after the last card sync: ')
    expect(text).toContain('+42 pictures (custom whole + art, default whole + art)')
  })

  it('shows a failed step and nothing before the first update', () => {
    const text = afterSyncText({ at: '2026-11-20T03:10:00+00:00', added: 0, error: 'x', steps: [{ index: 'dinov2-small', added: 0, error: 'disk full' }] })
    expect(text).toContain('failed: default whole')
    expect(afterSyncText(null)).toBeNull()
  })
})
