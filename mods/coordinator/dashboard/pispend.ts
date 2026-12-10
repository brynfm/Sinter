// Board page part: Pi's paid spend this month per provider (board `pi.spend`, j402), and on a capped provider's row
// the side bar's Set cap (j417): a `pi-cap` request, applied by `sessions.py requests` through `pi models budget`'s writer.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).

type PiSpendRow = import('../hooks/board').PiSummary['spend'][number]

const PI_LEVELS_SHOWN = ['warn', 'wind-down', 'spent'] // sessions_pi_board.py SHOWN_LEVELS
// What is typed in a cap box, by provider: kept through Save and redraws (a refusal keeps it to fix), dropped once
// the board shows that cap.
const piCapDrafts = new Map<string, string>()
const piCapCommand = (provider: string): string => `sessions.py pi models budget ${provider} --monthly-usd N`
const dollars = (usd: number): string => `$${usd.toFixed(2)}`

// A capped row's Set cap: a number box (the cap, or what is typed) and Save; Save posts the box's number, nothing when
// it is not one. The cap's range is `sessions.py requests`' to refuse; its reply shows with the other results.
const piCapControl = (provider: string, cap: number): HTMLElement | null => {
  if (!vscode) return null
  const box = h('input.cap', { type: 'number', min: 0, step: 0.01, value: piCapDrafts.get(provider) ?? String(cap),
    'aria-label': `${provider} monthly cap, USD`, 'data-focus': `pi-cap:${provider}`,
    oninput: () => { piCapDrafts.set(provider, box.value) } }) as HTMLInputElement
  const save = (): void => {
    const text = String(box.value ?? '').trim()
    const usd = Number(text)
    if (text === '' || !Number.isFinite(usd)) return
    ask({ kind: 'pi-cap', provider, usd })
  }
  return controls(box, h('button.ctl', { type: 'button', onclick: save,
    title: `Set ${provider}'s monthly Pi cap in USD, shared by every workspace. Without the side bar: ${piCapCommand(provider)}` },
  'Set cap'))
}

const renderPiSpend = (board: Board | null | undefined): void => {
  const el = document.getElementById('pi-spend') // an older index.html has none
  if (!el) return
  const rows: PiSpendRow[] = (board && board.pi && board.pi.spend) || []
  const out: HTMLElement[] = []
  for (const row of rows) {
    const draft = piCapDrafts.get(row.provider)
    if (draft !== undefined && row.budget !== null && Number(draft) === row.budget) piCapDrafts.delete(row.provider)
    const warn = PI_LEVELS_SHOWN.includes(row.level)
    // `asked` empties once no request waits (app.ts): only the row its request names says asked.
    const waiting = asked.kind === 'pi-cap' && asked.provider === row.provider && asked.usd !== undefined
    out.push(h('dt', {}, row.provider), h(`dd${warn ? '.warn' : ''}`, { title: `Set the cap: ${piCapCommand(row.provider)}` },
      row.budget === null ? null : meter(row.budget > 0 ? row.usd / row.budget : 1, warn),
      dollars(row.usd) + (row.budget === null ? '' : ` of ${dollars(row.budget)}`) + (warn ? ` (${row.level})` : ''),
      waiting ? h('span.muted', {}, ` asked ${dollars(asked.usd as number)}`) : null,
      row.budget === null ? null : piCapControl(row.provider, row.budget)))
  }
  el.hidden = out.length === 0
  const title = document.getElementById('pi-title')
  if (title) title.hidden = el.hidden
  fill(el, out)
}
