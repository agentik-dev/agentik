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
const PREFIX = 'Observer'
const STALE = 'stale; is watch running?'
const UNREADABLE = 'Observer: headline.json unreadable'
const NOTHING: ObserverBand = { text: '', waits: false }

type Headline = {
  v: 1; at: number; fresh_s: number; writer: string; line: string; waits: boolean
}

function isHeadline(value: unknown): value is Headline {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const data = value as Record<string, unknown>
  return data.v === 1 && typeof data.waits === 'boolean' && (data.writer === 'watch' || data.writer === 'report')
    && typeof data.line === 'string' && typeof data.at === 'number' && Number.isFinite(data.at)
    && typeof data.fresh_s === 'number' && Number.isFinite(data.fresh_s) && data.fresh_s >= 0
}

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
  let data: unknown
  try { data = JSON.parse(raw) } catch { return loud }
  if (!isHeadline(data)) return loud
  const { at, fresh_s: fresh, waits } = data
  const age = nowMs / 1000 - at
  if (age < FUTURE_S) return loud
  if (age > GONE_S) return NOTHING
  if (age > fresh) return { text: `${PREFIX} (${ago(age)}): ${STALE}`, waits: false }
  if (age > AGED_S) return { text: `${PREFIX} (${ago(age)}): ${data.line}`, waits }
  return { text: `${PREFIX}: ${data.line}`, waits }
}

const clip = (line: string, columns: number): string =>
  columns > 0 && line.length > columns ? line.slice(0, columns - 1) + '…' : line

export const register: Register = on => {
  let generation = 0
  let latest = 0
  let enabled = false
  let ready = false
  let publishing = Promise.resolve()
  const timers: Array<{ cancel(): void }> = []

  function dispose() {
    generation++
    enabled = false
    ready = false
    for (const timer of timers.splice(0)) {
      try { timer.cancel() } catch { /* already done */ }
    }
  }

  on('session.end', async ($, e, next) => {
    dispose()
    return next(e)
  }).catch(($, e, next) => next(e))

  on('session.start', async ($, e, next) => {
    dispose()
    const current = generation
    const r = await next(e)
    if (!e.isInteractive || current !== generation) return r
    if (await $.env.get('AGENTIK_LEGACY_ABOVE_PROMPT') !== '1') return r
    const [obs, xdg, home] = await Promise.all([
      $.env.get('AGENTIK_OBSERVER_STATE'), $.env.get('XDG_STATE_HOME'), $.env.get('HOME'),
    ])
    const file = headlinePath(obs ?? '', xdg ?? '', home ?? '')
    if (!file || current !== generation) return r

    enabled = true

    async function refresh() {
      if (current !== generation) return
      const request = ++latest
      const active = () => current === generation && request === latest
      const now = await $.clock.now()
      if (!active()) return
      let raw: string | null
      try { raw = await $.fs.read(file) } catch { raw = null }
      if (!active()) return
      const band = bandOf(raw, now)
      // A write already handed to the host must finish before the next commit.
      publishing = publishing.then(async () => {
        if (!active()) return
        const old = (await $.state.get(BAND))?.value
        if (!active()) return
        if (!ready || old?.text !== band.text || old.waits !== band.waits) {
          await $.state.set(BAND, band)
        }
        if (active()) ready = true
      }).catch(() => { if (active()) ready = false })
      await publishing
    }

    const tick = () => { void refresh().catch(() => { /* keep the last reading */ }) }
    timers.push($.clock.after(0, tick))
    timers.push($.clock.every(EVERY_MS, tick))
    return r
  }).catch(($, e, next) => next(e))

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const props = e.props
    if (!enabled || !ready || props.hasSurvey) return next(e)
    const current = generation
    const band = (await $.state.get(BAND))?.value
    if (!ready || !band?.text || current !== generation) return next(e)
    const below = await next(e).catch(() => null)
    if (current !== generation) return below
    const { Box, Text } = $.ui.resolve(e)
    const row = <Text dimColor={!band.waits}>{clip(band.text, props.bodyColumns ?? 0)}</Text>
    if (!below || typeof below !== 'object' || below.type === 'engine') return <Box flexDirection="column">{row}</Box>
    return <Box flexDirection="column">{row}{below}</Box>
  }).catch(($, e, next) => next(e))
}
