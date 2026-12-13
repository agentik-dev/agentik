// The observer's band above every session's prompt (band-r1 §1, §3, §4; slice 5 ruling 2).
// It reads one small file, `<state>/headline.json`, which `agentik-observer watch` and
// `report` write; it runs nothing, writes no file, takes no model turn and hooks no gating
// event, so it cannot refuse, rewrite or start anything. session.start reads three
// variables once, resolves the path as the Python `roots.resolve_observer` does (a leading
// `~/` expanded with HOME, F5) and, in an interactive session alone (F7), arms a read at
// once and one every 30 s. Each read turns the file into the one `$.state` value
// `observer.band` (`{text, waits}`), set only when it changed; ui.render on AbovePrompt
// draws that value over what the plugins beneath drew, never over the engine's own.
import type { Register } from 'claude-code'

import type { ObserverBand } from '../types'

const BAND = { plugin: 'observer', key: 'band' } as const
const NAME = 'headline.json'
const EVERY_MS = 30_000
const AGED_S = 120                 // past this, the line carries its age
const GONE_S = 24 * 3600           // past this, nothing is drawn: the owner stopped watching
const FUTURE_S = -60               // an age below this is a skewed clock: unreadable (F6)
const MAX_CHARS = 4096
const KEYS = ['v', 'at', 'fresh_s', 'writer', 'line', 'waits']
const PREFIX = 'Observer'
const STALE = 'stale; is watch running?'
const UNREADABLE = 'Observer: headline.json unreadable'
const NOTHING: ObserverBand = { text: '', waits: false }

let file = ''
let timers: Array<{ cancel: () => void }> = []
let legacyEnabled = false

const expand = (p: string, home: string): string =>
  home && (p === '~' || p.startsWith('~/')) ? home + p.slice(1) : p

const trim = (p: string): string => (p.length > 1 ? p.replace(/\/+$/, '') : p)

// band-r1 §6 line 10: the override, else XDG_STATE_HOME's folder, else HOME's.
function headlinePath(obs: string, xdg: string, home: string): string {
  if (obs) return `${trim(expand(obs, home))}/${NAME}`
  if (xdg) return `${trim(expand(xdg, home))}/agentik-observer/${NAME}`
  if (home) return `${trim(home)}/.local/state/agentik-observer/${NAME}`
  return ''
}

const ago = (age: number): string =>
  age < 3600 ? `${Math.floor(age / 60)} min ago` : `${Math.floor(age / 3600)} h ago`

// band-r1 §1: the file's text at `nowMs` as the band's value; NOTHING draws nothing.
function bandOf(raw: string | null, nowMs: number): ObserverBand {
  if (raw === null) return NOTHING
  const loud = { text: UNREADABLE, waits: true }
  if (raw.length > MAX_CHARS) return loud
  let data: any
  try { data = JSON.parse(raw) } catch { return loud }
  if (!data || typeof data !== 'object' || Array.isArray(data) || data.v !== 1) return loud
  if (KEYS.some(k => !(k in data))) return loud
  const at = Number(data.at)
  const fresh = Number(data.fresh_s)
  if (typeof data.at !== 'number' || typeof data.fresh_s !== 'number' || !Number.isFinite(at) || !Number.isFinite(fresh) || typeof data.line !== 'string') return loud
  const age = nowMs / 1000 - at
  if (age < FUTURE_S) return loud
  if (age > GONE_S) return NOTHING
  if (age > fresh) return { text: `${PREFIX} (${ago(age)}): ${STALE}`, waits: false }
  const waits = data.waits === true
  if (age > AGED_S) return { text: `${PREFIX} (${ago(age)}): ${data.line}`, waits }
  return { text: `${PREFIX}: ${data.line}`, waits }
}

const clip = (line: string, columns: number): string =>
  columns > 0 && line.length > columns ? line.slice(0, Math.max(1, columns - 1)) + '…' : line

async function refresh($: any): Promise<void> {
  try {
    if (!file) return
    const now = Number(await $.clock.now())
    let raw: string | null = null
    try { raw = String(await $.fs.read(file)) } catch { raw = null }
    const band = bandOf(raw, now)
    const held = await $.state.get(BAND)
    const old = held?.value
    if (!old || old.text !== band.text || old.waits !== band.waits) await $.state.set(BAND, band)
  } catch { /* a failed read draws what the last one drew */ }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const r = await next(e)
    for (const t of timers) { try { t.cancel() } catch { /* already done */ } }
    timers = []
    file = ''
    legacyEnabled = String((await $.env.get('AGENTIK_LEGACY_ABOVE_PROMPT')) ?? '') === '1'
    if (!legacyEnabled || (e as any)?.isInteractive !== true) return r
    const obs = String((await $.env.get('AGENTIK_OBSERVER_STATE')) ?? '')
    const xdg = String((await $.env.get('XDG_STATE_HOME')) ?? '')
    const home = String((await $.env.get('HOME')) ?? '')
    file = headlinePath(obs, xdg, home)
    if (!file) return r
    timers.push($.clock.after(0, () => { void refresh($) }))
    timers.push($.clock.every(EVERY_MS, () => { void refresh($) }))
    return r
  }).catch(($, e, next) => next(e))

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (!legacyEnabled) return next(e)
    const props: any = (e as any).props ?? {}
    if (props.hasSurvey === true) return next(e)
    const band: ObserverBand | undefined = (await $.state.get(BAND))?.value
    if (!band || !band.text) return next(e)
    let below: any = null
    try { below = await next(e) } catch { below = null }
    const { Box, Text } = $.ui.resolve(e)
    const row = <Text dimColor={!band.waits}>{clip(band.text, Number(props.bodyColumns ?? 0))}</Text>
    if (!below || typeof below !== 'object' || below.type === 'engine') return <Box flexDirection="column">{row}</Box>
    return <Box flexDirection="column">{row}{below}</Box>
  }).catch(($, e, next) => next(e))
}
