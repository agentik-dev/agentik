// The session plugin's hooks module (design/mod-r1.md §6 S1, packet M1): one read-only band
// above the prompt. At session.start it runs `agentik-session mod start` (5 s), which writes
// mod.json and prints the session's directory; the band reads meter.json and respawn.json
// there (and measure.json's window, packet S41) and draws one line, and admission's
// band.json a second (packet S27b). It keeps no figure a decision reads and needs no
// sibling plugin. The classic hooks in hooks.json decide everything; this only shows. Its
// one file is draft.json (packet sd1-draft-hold): the prompt box's unsent text, which the
// launcher holds a respawn for and a chain's successor restores.
//
// It is the plugin's one module (2.1.296 loads one per plugin and one unmatched hook per
// event), and it carries admission's code too, under its own heading below (packet S25
// ruling 1: the engine follows `$` into a function of this same file only, never across an
// import, so admission's handlers cannot live in a sibling file). Its session.start and
// turn.complete run the band's part and admission's, each part's failure caught so neither
// skips the other or `next`; admission's other four hooks are registered once. Its one
// session.measure handler runs the measure's part (packet M2, below admission's heading) and
// admission's reading, each bounded and caught, after `next`.
import type { EngineInterface, Register } from 'claude-code'

const STALE_S = 120
const EVERY_MS = 5000
const MAX_TRIES = 24      // `mod start` retried while the dir is unknown: 2 min of ticks
const NO_METER = 'session: no meter · agentik-session doctor'
// design/04 §2: the tool under this plugin's own root, never PATH. A rejected run is the
// caller's one debug line, as every failure of the mod is.
const TOOL = 'agentik-session'
async function runTool($: EngineInterface, argv: string[], opts: any): Promise<any> {
  // With no absolute root the path would be relative, `undefined/bin/...`, and could run a file
  // in the cwd: no process, so the band says no meter, as on a refusal.
  const root: unknown = $.plugin.root
  if (typeof root !== 'string' || !root.startsWith('/')) throw new Error('no absolute plugin root')
  return await $.process.run([`${root}/bin/${argv[0]}`, ...argv.slice(1)], opts)
}

const clip = (line: string, columns: number): string =>
  columns > 0 && line.length > columns ? line.slice(0, Math.max(1, columns - 1)) + '…' : line

const pct = (n: unknown): string => `${Math.round(Number(n))}%`

// Packet S34 ruling 6: a turn the model's rate limit ended (limited.json, the StopFailure
// hook's) and no later turn end (turn-ended.json) names /model, in place of the zone word,
// or of `no meter` before the first meter. The twin of mod.py's limit_note (one fixture in
// session.test.ts pins both).
export const LIMIT_NOTE = "limit: the model's limit ended the last turn; /model to switch"
const stampAt = (text: string | null): number | null => {
  try {
    const at = text === null ? null : JSON.parse(text)?.at
    return typeof at === 'number' && Number.isFinite(at) ? at : null
  } catch { return null }
}
export const limitNote = (limited: string | null, turnEnded: string | null): string | null => {
  let d: any = null
  try { d = limited === null ? null : JSON.parse(limited) } catch { d = null }
  if (!d || typeof d !== 'object' || Array.isArray(d) || d.error !== 'rate_limit') return null
  const at = stampAt(limited)
  const ended = stampAt(turnEnded)
  return at === null || (ended !== null && at <= ended) ? null : LIMIT_NOTE
}

// Packet S41: the model and the window at the head of the line, the twin of mod.py's
// model_name, window_label and facts (one fixture in session.test.ts pins both). The model
// is meter.json's, `claude-<family>-<major>-<minor>` shortened, any other id as given and
// clipped; the window is meter.json's (the one its ceilings apply), `1M`, `<n>K`, or under
// 1000 the figure, and the engine's (measure.json's context.window) beside it in brackets
// when the two labels differ: the meter takes the engine's window, so the brackets mean it
// has not caught up with the latest reading, and its next tool closes them (window-r1 R8).
const MODEL_ID = /^claude-([a-z]+)-(\d+)-(\d{1,2})(?:-\d{8})?$/   // a dated id with no minor: as given
const MODEL_CLIP = 24
export const modelName = (v: unknown): string | null => {
  if (typeof v !== 'string' || v === '') return null
  const m = MODEL_ID.exec(v)
  if (m) return `${m[1]} ${m[2]}.${m[3]}`
  const cs = Array.from(v)              // code points, as mod.py counts them: never half a pair
  return cs.length > MODEL_CLIP ? cs.slice(0, MODEL_CLIP - 1).join('') + '…' : v
}
export const windowLabel = (v: unknown): string | null => {
  if (typeof v !== 'number' || !Number.isFinite(v) || v < 1) return null
  return v === 1000000 ? '1M' : v < 1000 ? `${Math.floor(v)}` : `${Math.floor(v / 1000)}K`
}
const obj = (v: unknown): any => (v && typeof v === 'object' && !Array.isArray(v) ? v : null)
export const lineFacts = (m: any, measure: any): string | null => {
  const meter = obj(m)
  const name = modelName(meter?.model)
  const w = windowLabel(meter?.window)
  const e = windowLabel(obj(obj(measure)?.context)?.window)
  const win = w !== null && e !== null && e !== w ? `${w} (engine ${e})` : w ?? (e !== null ? `engine ${e}` : null)
  const parts = [name, win].filter((p): p is string => p !== null)
  return parts.length ? parts.join(' · ') : null
}

// Packet rc1 R3: the marker's word. A chained marker (`chain` a non-empty string) whose
// respawn-main.json is absent, does not parse, or holds an `at` before the marker's `written`
// reads `respawn unconfirmed`, since the launcher will not restart the sitting on it; any
// other marker, one with no chain or one that does not parse, reads `respawn marked`. The
// hash is the launcher's and the prompt line's test, never the band's.
export const respawnWord = (marker: string, confirm: string | null): string => {
  let mk: any = null
  try { mk = obj(JSON.parse(marker)) } catch { mk = null }
  if (!mk || typeof mk.chain !== 'string' || mk.chain === '') return 'respawn marked'
  let c: any = null
  try { c = confirm === null ? null : obj(JSON.parse(confirm)) } catch { c = null }
  const num = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)
  if (!c || !num(c.at)) return 'respawn unconfirmed'
  return num(mk.written) && c.at < mk.written ? 'respawn unconfirmed' : 'respawn marked'
}

// ---- The countdown (packet cd1-respawn-countdown) ----
// The respawn part of the line: its word, its colour and whether it is counted, which leaves
// the reading's age out. The moment is the launcher's own rule (chain.py `_ready` and check
// (e)), from the files it and the hooks write: the later of the turn's end plus `settle` and
// `floor_until`. The launcher's grace comes after the process has gone, so it is not counted
// in. The launcher is the one judge: a file that is stale, unreadable or from the future, and
// a hold for any other reason, give the words that stood before. tests/
// test_cd1_respawn_countdown.py holds the moment to the launcher's.
const CD_RED_S = 10                 // the last seconds, red
const CD_OVERDUE_S = 30             // chain.py's kill_grace: past it no launcher is ending it
const CD_AT_FLOOR = 1e9             // chain.py AT_FLOOR: below it no time
const CD_AHEAD_S = 10_000_000       // resolver.RESPAWN_MAX: a moment past it is none of ours
export type RespawnFiles = { marker: string | null, confirm: string | null, held: string | null,
  guards: string | null, ended: string | null, activity: string | null, first: string | null,
  helper?: string | null, open?: boolean | null }   // `open`: a helper's call or park stands; null, not known
export type RespawnPart = { word: string, color: 'yellow' | 'red', counted: boolean }
const doc = (text: string | null): any => {
  try { return text === null ? null : obj(JSON.parse(text)) } catch { return null }
}
// `1:12`, and from an hour up `1:02:05`; part of a second is the next second.
const cdSeconds = (left: number): number => Math.max(0, Math.ceil(left - 0.001))
const cdClock = (n: number): string => {
  const p = (x: number): string => String(x).padStart(2, '0')
  const h = Math.floor(n / 3600), m = Math.floor(n / 60) % 60
  return h > 0 ? `${h}:${p(m)}:${p(n % 60)}` : `${m}:${p(n % 60)}`
}
export const respawnPart = (f: RespawnFiles, sid: string, nowMs: number): RespawnPart | null => {
  const marked = f.marker === null ? null : respawnWord(f.marker, f.confirm)
  const word = heldWord(f.held, sid) ?? marked
  if (word === null) return null
  const today: RespawnPart = { word, color: 'yellow', counted: false }
  const now = nowMs / 1000
  // A time that has come: the writers' clock is this one's, so a second covers its rounding.
  const past = (v: unknown): v is number =>
    typeof v === 'number' && Number.isFinite(v) && v >= CD_AT_FLOOR && v <= now + 1
  const mk = doc(f.marker), conf = doc(f.confirm)
  if (marked !== 'respawn marked' || !sid || mk?.session !== sid || !past(mk.written)
    || typeof mk.chain !== 'string' || mk.chain === '' || !past(conf?.at)) return today
  const h = doc(f.held)
  const reason = h !== null && h.session === sid ? h.reason : null
  const holds = reason === 'helpers' || reason === 'draft'
  if (f.held !== null && h === null) return today
  if (reason !== null && !(past(h.since) && (holds || reason === 'floor'))) return today
  const count = (v: unknown): v is number =>
    typeof v === 'number' && Number.isInteger(v) && v >= 0 && v <= CD_AHEAD_S
  const gd = doc(f.guards)
  const g = gd !== null && gd.session === sid && count(gd.settle) && count(gd.hold_max) ? gd : null
  const near = (v: unknown): v is number =>
    typeof v === 'number' && Number.isFinite(v) && v <= now + CD_AHEAD_S
  // The launcher's end, where the turn's end stands: after the mark, and nothing ran since.
  const te = doc(f.ended)?.at, act = doc(f.activity)?.at
  const stood = g !== null && near(g.floor_until) && past(te) && te > mk.written && past(act) && act <= te
  // The ceiling: held.json's own `until`, else the first mark plus `hold_max` as chain.py's
  // first_mark reads it. Past it the launcher waits on no helper and no draft.
  const fm = doc(f.first)
  const first = fm !== null && fm.session === sid && typeof fm.at === 'number' && fm.at >= CD_AT_FLOOR
    && fm.at <= 1e11 ? fm.at : mk.written
  const ceiling = near(h?.until) && h.until >= CD_AT_FLOOR ? h.until
    : g !== null && g.hold_max > 0 && past(first) ? first + g.hold_max : null
  // With no helper's call open the helpers hold by their stamp alone, `settle` long (chain.py's
  // helper_hold), so a helper that has handed back leaves a known moment (review 1, H1).
  const ha = doc(f.helper ?? null)?.at
  const quiet = g !== null && f.open === false && past(ha) ? Math.min(ha + g.settle, ceiling ?? Infinity) : null
  const settled = stood ? Math.max(te + g.settle, quiet ?? 0) : 0
  const end = stood ? Math.max(settled, g.floor_until) : null
  // held.json says the floor alone while a helper is out behind it (review 1, note 2).
  const behind = reason === 'floor' && f.open === true && end !== null && (ceiling === null || ceiling > end)
  if (behind || reason === 'draft' || (reason === 'helpers' && (quiet === null || end === null))) {
    if (ceiling !== null && end !== null && Math.max(ceiling, end) - now < -CD_OVERDUE_S) return today
    const n = ceiling === null ? null : cdSeconds(Math.max(ceiling, end ?? ceiling) - now)
    return { word: `respawn held: ${behind ? 'helpers' : reason}${n ? ` at most ${cdClock(n)}` : ''}`,
             color: ceiling !== null && n !== null && (now >= ceiling || n <= CD_RED_S) ? 'red' : 'yellow',
             counted: true }
  }
  if (end === null || end - now < -CD_OVERDUE_S) return today
  const n = cdSeconds(end - now)
  return { word: `respawn ${g.floor_until > settled ? 'at the floor in' : 'in'} ${cdClock(n)}`,
           color: n <= CD_RED_S ? 'red' : 'yellow', counted: true }
}

// One line as the engine's Text, clipped to the columns; the part `[start, length, color]` is a
// Text inside it with `color`, the mod API's own property, and the rest keeps its colour.
const paint = (line: string, columns: number, part: [number, number, string] | null = null): any => {
  const text = clip(line, columns)
  if (part === null || part[0] < 0 || part[0] >= text.length) return { type: 'Text', props: {}, children: [text] }
  const [a, size, color] = part
  const kids = [text.slice(0, a), { type: 'Text', props: { color }, children: [text.slice(a, a + size)] }, text.slice(a + size)]
  return { type: 'Text', props: {}, children: kids.filter(k => k !== '') }
}

// cd1: a `counted` respawn part leaves the age out, and goes before the turns figure where
// `columns` would clip it.
export const bandLine = (meter: string | null, respawn: boolean | string, nowMs: number,
                         limited: string | null = null, turnEnded: string | null = null,
                         measure: string | null = null, counted = false, columns = 0): string => {
  let m: any = null
  try { m = meter === null ? null : JSON.parse(meter) } catch { m = null }
  const note = limitNote(limited, turnEnded)
  if (!m || typeof m !== 'object' || m.zone === undefined) return note ? `session: ${note}` : NO_METER
  let x: any = null
  try { x = measure === null ? null : JSON.parse(measure) } catch { x = null }
  const facts = lineFacts(m, x)
  // Packet pl1 R2: the zone's word is said unless it is `clear`; `status` keeps `zone clear`.
  const zone = note ?? (m.zone === 'clear' ? null : m.zone)
  // Packet sd1-opus-default D4: the context ceiling the percent is a share of, in brackets.
  const ceil = windowLabel(obj(m.ceilings)?.context)
  const head = `session: ${facts ? `${facts} · ` : ''}ctx ${pct(m.pct_context)}${ceil === null ? '' : ` (${ceil})`}`
  const turns = ` · turns ${pct(m.pct_turns)}${zone === null ? '' : ` · ${zone}`}`
  const word = respawn ? ` · ${typeof respawn === 'string' ? respawn : 'respawn marked'}` : ''
  let line = head + turns + word
  if (counted) return columns > 0 && line.length > columns ? head + word + turns : line
  const age = Math.floor((nowMs - Date.parse(String(m.ts))) / 1000)
  if (Number.isFinite(age) && age > STALE_S) line += ` · ${age}s old`
  return line
}

// ---- Admission's line (design/admission-r1.md §3.5, packet S27b): it shows. ----
// `agentik-session admission` rewrites <state>/admission/band.json after the ledger's lock,
// under band.lock, at every record and admit; the band draws it under the session's line.
// This is the twin of Python's band_line (one fixture in session.test.ts pins both): a part
// with no figure is left out, no mode's word (packet pl1 R1: `status` says it), and the age
// past 120 s last; the reset reads `week resets HH:MM (h:mm), 5h HH:MM` when band.json's bound is
// the seven-day one: `until` the weekly reset, resetsAt the five-hour one.
const ISO = /^\d{4}-\d{2}-\d{2}T(\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})$/
const fig = (v: unknown): number | null => typeof v === 'number' && Number.isFinite(v) ? v : null
const whole = (n: number): string => String(Math.round(n))

// A band time, as written: HH and MM from the string's own digits (band.json's resetsAt is
// local with its offset), and its instant; null unless a strict zoned ISO string.
const wall = (v: unknown): [string, string, number] | null => {
  const m = typeof v === 'string' ? ISO.exec(v) : null
  const t = m ? Date.parse(String(v)) : NaN
  return m && Number.isFinite(t) ? [m[1], m[2], t] : null
}

// band.json beside the sessions: `<state>/sessions/<id>` is what `mod start` prints.
const bandPath = (d: string): string => {
  const m = /^(.*)\/sessions\/[^/]+\/?$/.exec(d)
  return m ? `${m[1]}/admission/band.json` : ''
}

// The band this session draws (packet S35 ruling 5), the twin of Python's session_band:
// band.json's accounts[sessions[id]] when both are there and it is an object; else the top
// level, which is all a band.json from before S35, or with one account, holds.
const own = (o: any, k: unknown): any =>
  o && typeof o === 'object' && !Array.isArray(o) && typeof k === 'string'
    && Object.prototype.hasOwnProperty.call(o, k) ? o[k] : undefined
export const sessionBand = (b: any, id: string): any => {
  const a = own(b.accounts, own(b.sessions, id))
  return a && typeof a === 'object' && !Array.isArray(a) ? a : b
}

// A stamp's weekday from its own date digits (packet S43 ruling 2): arithmetic, so no locale,
// no system zone and no runtime's date parser; null for a date that does not exist, which
// Python's _wall refuses and this file's Date.parse may roll forward.
const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const MONTH_DAYS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
const MONTH_SHIFT = [0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4]
const weekday = (v: string): string | null => {
  const y = Number(v.slice(0, 4)), m = Number(v.slice(5, 7)), d = Number(v.slice(8, 10))
  const leap = y % 4 === 0 && (y % 100 !== 0 || y % 400 === 0)
  if (y < 1 || m < 1 || m > 12 || d < 1 || d > MONTH_DAYS[m - 1] + (m === 2 && leap ? 1 : 0)) return null
  const z = m < 3 ? y - 1 : y
  return WEEKDAYS[(z + Math.floor(z / 4) - Math.floor(z / 100) + Math.floor(z / 400) + MONTH_SHIFT[m - 1] + d) % 7]
}

// The line's last part: the age past STALE_S (no mode's word since packet pl1 R1).
const lineEnd = (b: any, nowMs: number): string[] => {
  const parts: string[] = []
  const a = wall(b.at)
  const age = a ? Math.floor((nowMs - a[2]) / 1000) : NaN
  if (Number.isFinite(age) && age > STALE_S) parts.push(`${age}s old`)
  return parts
}

// The mix's parts after the 7d part (packet S53 ruling 6, NICE n15, as pl1 R1 left it), the
// twin of Python's _mix_part: `reset now` while the mix says so, then `resets 2` with ` by Ddd
// HH:MM` while `until` is ahead, a count drawn under 1 left out with its `by` (packet pl2
// R2); nothing with no mix, no points or no budgets. The shares,
// `next <family>` and `mix no reading` are `status`'s since pl1. Rounded as _pct is,
// floor(x + 0.5), all digits past 1e21; it never throws, so a malformed mix leaves the line
// as it was.
const isMap = (v: unknown): boolean => !!v && typeof v === 'object' && !Array.isArray(v)
const pctOf = (n: number): string => {
  const r = Math.floor(n + 0.5)
  return Math.abs(r) < 1e21 ? String(r) : BigInt(r).toString()
}
export const mixPart = (mx: any, nowMs: number): string[] => {
  try {
    if (!isMap(mx)) return []
    const pts = own(mx, 'points'), bud = own(mx, 'budgets')
    if (!isMap(pts) || !isMap(bud)) return []
    const out: string[] = own(mx, 'reset') === true ? ['reset now'] : []
    const left = fig(own(mx, 'resets_left')), until = own(mx, 'until')
    if (left !== null && Math.floor(left + 0.5) < 1) return out
    const u = wall(until), day = u ? weekday(String(until)) : null
    let tail = left !== null ? `resets ${pctOf(left)}` : ''
    if (u && day && u[2] > nowMs) tail = `${tail} by ${day} ${u[0]}:${u[1]}`.trim()
    if (tail) out.push(tail)
    return out
  } catch {
    return []
  }
}

// The time left to the week's reset (packet pl2 R3), the twin of Python's week_left: `(5d4h)`
// from a day up, `(4h30)` under one, never below `(0h00)`; and the week's part it closes.
const weekLeft = (t: number, nowMs: number): string => {
  const n = Math.max(0, Math.floor((t - nowMs) / 60000))
  return n >= 1440 ? `(${Math.floor(n / 1440)}d${Math.floor((n % 1440) / 60)}h)`
    : `(${Math.floor(n / 60)}h${String(n % 60).padStart(2, '0')})`
}
const weekPart = (v: unknown, nowMs: number): string | null => {
  const w = wall(v), day = w ? weekday(String(v)) : null
  return w && day ? `week resets ${day} ${w[0]}:${w[1]} ${weekLeft(w[2], nowMs)}` : null
}

// A `none` entry's parts (packet S43), the twin of Python's _line_none: `until` first, else
// `resetsAt`, both the week's, with the time left (pl2 R3); the band's word is `status`'s
// since pl1. No countdown, ceiling, room or deferred.
// `head` is `5h no reading` on a five-hour login's week (packet S51). Packet al15c-band-words:
// `sub N` in the helpers' place when `sub` is given.
const lineNone = (b: any, nowMs: number, head = 'no 5h window', lane: string | null = null,
                  sub: number | null = null): string[] => {
  const parts = [head]
  const p7 = fig(b.P7), running = fig(b.running)
  if (p7 !== null) parts.push(`7d ${whole(p7)}%`)
  parts.push(...mixPart(b.mix, nowMs))
  for (const v of [b.until, b.resetsAt]) {
    const part = weekPart(v, nowMs)
    if (part) {
      parts.push(part)
      break
    }
  }
  if (sub !== null) parts.push(`sub ${sub}`)   // packet al15c-band-words B1: this session's
  else if (running !== null) parts.push(`${whole(running)} ${whole(running) === '1' ? 'helper' : 'helpers'}`)
  if (lane) parts.push(lane)                    // packet al5-band: after the helpers
  return [...parts, ...lineEnd(b, nowMs)]
}

// ---- The API lane's running agents of this session (packet al5-band) ----
// The other plugin's live records, read as files under the folder `mod start` names (the
// account's home from the password database): no process, no import. Only the owner's band
// shows them; the prompt hook's line is the model's and leaves them out (R6). The twins of
// Python's api_records and api_part.
const API_SCHEMA = 'agentik.api.live/1'
const API_BEAT_MS = 30000
const API_FILES = 16
const API_MAX = 64 * 1024
const API_TYPE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/
const API_BEAT = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,9}))?Z$/
const MONTH_LEN = (y: number, m: number): number =>
  m === 2 ? (y % 4 === 0 && (y % 100 !== 0 || y % 400 === 0) ? 29 : 28) : [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
const apiBeatMs = (v: unknown): number | null => {
  const m = typeof v === 'string' ? API_BEAT.exec(v) : null
  if (!m) return null
  const [y, mo, d, h, mi, s] = m.slice(1, 7).map(Number)
  if (y < 1 || mo < 1 || mo > 12 || d < 1 || d > MONTH_LEN(y, mo) || h > 23 || mi > 59 || s > 59) return null
  const t = new Date(0)
  t.setUTCFullYear(y, mo - 1, d)
  t.setUTCHours(h, mi, s, Number((m[7] ?? '0').slice(0, 3).padEnd(3, '0')))
  return t.getTime()
}
// Packet sb1-band-dollars: `spend`, spend.json's text, adds spendPart after the count
// (`api 3 · $3.40 today`), and stands alone as `api · $3.40 today` with none counting.
export const apiPart = (texts: string[], nowMs: number, spend: string | null = null): string | null => {
  const by = new Map<string, number>()
  for (const text of texts) {
    let r: any = null
    try { r = JSON.parse(text) } catch { continue }
    if (!isMap(r) || own(r, 'schema') !== API_SCHEMA || own(r, 'ended') !== null) continue
    const running = own(r, 'running'), beat = apiBeatMs(own(r, 'beat'))
    if (!Array.isArray(running) || beat === null || Math.abs(nowMs - beat) > API_BEAT_MS) continue
    for (const a of running) {
      const typ = isMap(a) ? own(a, 'type') : undefined
      if (typeof typ === 'string' && API_TYPE.test(typ)) by.set(typ, (by.get(typ) ?? 0) + 1)
    }
  }
  // packet al15c-band-words B2: the count alone; `agents status` lists the kinds
  const n = [...by.values()].reduce((m, k) => m + k, 0), dollars = spendPart(spend, nowMs)
  if (dollars) return by.size === 0 ? `api · ${dollars}` : `api ${n} · ${dollars}`
  return by.size === 0 ? null : `api ${n}`
}

// ---- The API lane's dollars today (packet sb1-band-dollars) ----
// `<state>/spend.json`, the lane's day and month sums, written at each reserve and settle; its
// report.band is the reference text. The twins of Python's spend_part and api_spend.
const SPEND_SCHEMA = 'agentik.api.spend/1'
const SPEND_MAX = 4096                  // bytes the file may hold; the writer's is under 300
const USD_SHOWN = 1e21                  // past it toFixed prints no digits
// Python's '%.2f' and round(x, 6): the exact value rounded half to even. toFixed takes the
// larger of a tie, and a tie at d places is exact only where x times 2^(d+1) is an odd integer,
// so there an odd last digit steps down by one, which never borrows.
const fixedEven = (x: number, d: number): string => {
  const s = x.toFixed(d), q = x * 2 ** (d + 1), last = s.charCodeAt(s.length - 1) - 48
  return Number.isInteger(q) && Math.abs(q) % 2 === 1 && last % 2 === 1 ? s.slice(0, -1) + String(last - 1) : s
}
const spendNum = (v: unknown): number | null => (typeof v === 'number' ? v : null)
const two = (n: number): string => String(n).padStart(2, '0')
export const spendPart = (text: string | null, nowMs: number): string | null => {
  if (text === null) return null
  let r: any = null
  try { r = JSON.parse(text) } catch { return null }
  if (!isMap(r) || own(r, 'schema') !== SPEND_SCHEMA) return null
  const t = new Date(nowMs), y = t.getUTCFullYear(), mo = t.getUTCMonth() + 1
  const month = `${String(y).padStart(4, '0')}-${two(mo)}`
  const usd = spendNum(own(r, 'day_usd'))
  if (own(r, 'day') !== `${month}-${two(t.getUTCDate())}` || usd === null || !(usd > 0 && usd < USD_SHOWN)) return null
  let out = `$${fixedEven(usd, 2)} today`
  const key = spendNum(own(r, 'max_month_usd'))
  if (key !== null && key > 0 && own(r, 'month') === month) {
    const gone = (t.getUTCDate() - 1) * 86400 + t.getUTCHours() * 3600 + t.getUTCMinutes() * 60 + t.getUTCSeconds()
    const pace = Number(fixedEven(key * (gone / (MONTH_LEN(y, mo) * 86400)), 6))
    if ((spendNum(own(r, 'month_usd')) ?? 0) > pace + 1e-9) out += ' · month over pace'
  }
  return out
}

// This session's helpers in flight, band.json's `subs[id]` (packet al15c-band-words), the twin
// of Python's sub_count: 0 where the band, the map or a whole number at or above 0 is missing.
export const subCount = (band: string | null, id: string): number => {
  try {
    const b = band === null ? null : JSON.parse(band)
    const of = isMap(b) ? own(b, 'subs') : undefined
    const n = isMap(of) && id ? own(of, id) : undefined
    return typeof n === 'number' && Number.isInteger(n) && n >= 0 ? n : 0
  } catch {
    return 0
  }
}
// The first API_FILES `.json` regular files of at most API_MAX bytes, by name, each read as a
// range, which the host refuses for a pipe, socket or device: a FIFO never hangs the band.
// fs.list's kind is the entry's own, so a link is `other`, never followed.
async function apiRecords($: EngineInterface, folder: string): Promise<string[]> {
  let entries: any[] = []
  try { entries = list(await $.fs.list(folder)) } catch { return [] }
  const names = entries.filter((e: any) => isMap(e) && typeof e.name === 'string' && e.name.endsWith('.json')
    && e.kind === 'file' && e.isLink !== true && typeof e.size === 'number' && e.size <= API_MAX)
    .map((e: any) => String(e.name)).sort((x, y) => (x < y ? -1 : x > y ? 1 : 0)).slice(0, API_FILES)
  const out: string[] = []
  for (const name of names) {
    try {
      const text = String(await $.fs.read(`${folder}/${name}`, { length: API_MAX + 1 }))
      if (text.length <= API_MAX) out.push(text)
    } catch { /* a record that cannot be read counts nothing */ }
  }
  return out
}

// spend.json beside the lane's live folder (`<state>/live/<session>`): read only where the
// state folder's listing names it a file of at most SPEND_MAX bytes, never a link, pipe or folder.
async function apiSpend($: EngineInterface, live: string): Promise<string | null> {
  const state = /^(\/.*)\/live\/[^/]+\/?$/.exec(live)?.[1]
  if (!state) return null
  let entries: any[] = []
  try { entries = list(await $.fs.list(state)) } catch { return null }
  if (!entries.some((e: any) => isMap(e) && e.name === 'spend.json' && e.kind === 'file' && e.isLink !== true
    && typeof e.size === 'number' && e.size <= SPEND_MAX)) return null
  try {
    const text = String(await $.fs.read(`${state}/spend.json`, { length: SPEND_MAX + 1 }))
    return text.length <= SPEND_MAX ? text : null
  } catch { return null }
}

// Packet al15c-band-words: `sub`, given on the owner's band (subCount), draws `sub N` in the
// helpers part's place; with none, the login's `helpers n/m`, the form Python's prompt line keeps.
// Packet sb1-band-dollars: `spend`, spend.json's text, adds the lane's dollars to the api part.
export const admissionLine = (band: string | null, nowMs: number, id = '',
                              api: string[] = [], sub: number | null = null,
                              spend: string | null = null): string | null => {
  let b: any = null
  try { b = band === null ? null : JSON.parse(band) } catch { b = null }
  if (!b || typeof b !== 'object' || Array.isArray(b)) return null
  b = sessionBand(b, id)
  const lane = api.length || spend !== null ? apiPart(api, nowMs, spend) : null   // al5-band, sb1
  if (b.window === 'none') return lineNone(b, nowMs, 'no 5h window', lane, sub).join(' · ')
  const P = fig(b.P), peak = fig(b.peak), c = fig(b.ceiling)
  if (b.window === 'five_hour' && P === null && c === null) return lineNone(b, nowMs, '5h no reading', lane, sub).join(' · ')
  const parts = [P === null ? '5h no reading' : `5h ${whole(P)}%` + (peak !== null ? ` → ${whole(peak)}%` : '')]
  const w = wall(b.resetsAt), u = wall(b.until)
  const left = (x: [string, string, number]): string => {
    const n = Math.max(0, Math.floor((x[2] - nowMs) / 60000))
    return `(${Math.floor(n / 60)}h${String(n % 60).padStart(2, '0')})`
  }
  const slotted = b.bound === 'seven_day' && !!u
  if (slotted && u) parts.push(`week resets ${u[0]}:${u[1]} ${left(u)}` + (w ? `, 5h ${w[0]}:${w[1]}` : ''))
  else if (w) parts.push(`resets ${w[0]}:${w[1]} ${left(w)}`)
  // packet pl2 R3b: `helpers n/m`, n running of n plus the room; `n helpers` with no room
  const running = fig(b.running), room = fig(b.room)
  if (sub !== null) parts.push(`sub ${sub}`)                 // packet al15c-band-words B1, B3
  else if (running !== null && room !== null) parts.push(`helpers ${whole(running)}/${String(Math.round(running) + Math.round(room))}`)
  else if (running !== null) parts.push(`${whole(running)} ${whole(running) === '1' ? 'helper' : 'helpers'}`)
  if (lane) parts.push(lane)
  const d = fig(b.deferred), p7 = fig(b.P7)
  if (d !== null && Math.round(d) >= 1) parts.push(`${whole(d)} deferred`)
  if (p7 !== null) parts.push(`7d ${whole(p7)}%`)
  parts.push(...mixPart(b.mix, nowMs))
  const week = slotted ? null : weekPart(b.week_resets, nowMs)    // pl2 R3: the week closes it
  return [...parts, ...(week ? [week] : []), ...lineEnd(b, nowMs)].join(' · ')
}

// Packet cd1-respawn-countdown C5 (the owner, 2026-12-02): `7d <n>%` alone is coloured, by the
// figure as drawn, so no form of the line can colour another than it says.
const WEEK_PART = /(?:^| · )(7d (-?\d+)%)(?= · |$)/
const weekPaint = (line: string): [number, number, string] | null => {
  const m = WEEK_PART.exec(line)
  if (!m) return null
  const n = Number(m[2])
  return [m.index + m[0].length - m[1].length, m[1].length, n >= 95 ? 'red' : n > 80 ? 'yellow' : 'green']
}

// ---- Admission (design/admission-r1.md §3.1, packet S25): it observes. ----
// Six hooks hand what they see to `agentik-session admission record` through runTool
// (5 s), which keeps one line per event on the machine's admission ledger; the policy lives
// in the tool, this is glue. They never refuse and never rewrite: every hook returns what
// `next` settled to, a failed record is one debug line, and a spawn's prompt and a
// message's text are never sent. They write no file and need no sibling plugin.
const LIMIT_MS = 5000
const BOUND_MS = 1000
const DEBUG = { to: 'debug' as const }
const LATE = Symbol('late')

const str = (v: unknown): string | null => (typeof v === 'string' ? v : null)
const bool = (v: unknown): boolean | null => (typeof v === 'boolean' ? v : null)
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : [])
// One reading per window, by the fields the types name (SessionRateLimit), read defensively.
const limits = (v: unknown): unknown[] =>
  list(v).map((r: any) => ({ kind: str(r?.kind), percentUsed: num(r?.percentUsed),
    resetsAt: str(r?.resetsAt) }))

const admissionArgv = (id: unknown): string[] =>
  [TOOL, 'admission', 'record', '--session', String(id)]
const exited = (fields: Record<string, unknown>, r: any): string | null =>
  Number(r?.exitCode) === 0 ? null
    : `admission: record ${fields.kind}: exit ${r?.exitCode}: ${String(r?.stderr ?? '').trim()}`.slice(0, 300)
const failed = (fields: Record<string, unknown>, err: any): string =>
  `admission: record ${fields.kind}: ${String(err?.message ?? err)}`.slice(0, 300)

// A host call raced against a short wait (fix round 1, F2): one that never answers leaves
// LATE after BOUND_MS, never a hung hook. A refused clock leaves the call unbounded.
async function within<T>($: EngineInterface, call: () => Promise<T>,
  ms = BOUND_MS): Promise<T | typeof LATE> {
  let wait: Promise<typeof LATE>
  try { wait = $.clock.sleep(ms).then(() => LATE, () => new Promise<typeof LATE>(() => {})) }
  catch { wait = new Promise<typeof LATE>(() => {}) }
  return Promise.race([(async () => call())(), wait])
}

// One record call, under `id` or the session's own id; it never throws: a non-zero exit, a
// rejection or a timeout is one debug line, and the id read and the log are each bounded.
// Packet S54 R9: exit 3 is the ledger lock's refusal, nothing written, so the call runs once
// more at RETRY_MS; never on another exit, a rejection or a timeout, since a cut call may have
// written. The debug line is the last attempt's.
const RETRY_MS = 3000
async function record($: EngineInterface, fields: Record<string, unknown>, id: string | null = null,
  timeoutMs = LIMIT_MS): Promise<void> {
  try {
    const who = id ?? await within($, () => $.session.id())
    if (who === LATE) throw new Error(`no session id in ${BOUND_MS} ms`)
    const stdin = JSON.stringify(fields)
    let r = await runTool($, admissionArgv(who), { stdin, timeoutMs })
    if (Number(r?.exitCode) === 3) r = await runTool($, admissionArgv(who), { stdin, timeoutMs: RETRY_MS })
    const line = exited(fields, r)
    if (line) await within($, () => $.ui.log(line, DEBUG))
  } catch (err) { try { await within($, () => $.ui.log(failed(fields, err), DEBUG)) } catch { /* nothing */ } }
}

// session.start's part, after `next`: `start`, and whether the session is interactive.
async function admitStart($: EngineInterface, e: unknown): Promise<void> {
  await record($, { kind: 'start', interactive: bool((e as any)?.isInteractive) })
}

// turn.complete's part, after `next`: a helper's turn (it carries agentId) is `done`.
async function admitDone($: EngineInterface, e: unknown): Promise<void> {
  const x: any = e
  if (!str(x?.agentId)) return
  await record($, { kind: 'done', agentId: str(x.agentId), durationMs: num(x.durationMs),
    usage: x.usage && typeof x.usage === 'object' ? x.usage : null })
}

// The verdict, observed (design/admission-r1.md §3.3, packet S26 ruling 6): before `next`,
// `agentik-session admission admit` decides the spawn or the resume and appends its verdict
// line. In observe the answer is one debug line and `next(e)` always follows, whatever it
// says: a refusal, an exit, a rejection or a late answer is a debug line too. The whole call
// (the id read, the run and the answer's log) is raced against ADMIT_MS, the lock waiting at
// most 2 s, so the usage read, admit and a late line keep `next` within about 5 s (fix round
// 1, F4). S27a makes it refuse.
const ADMIT_MS = 3000
const admitArgv = (id: unknown): string[] =>
  [TOOL, 'admission', 'admit', '--session', String(id)]

async function admitCall($: EngineInterface, fields: Record<string, unknown>,
  say: (line: string) => Promise<void>): Promise<void> {
  const who = await within($, () => $.session.id())
  if (who === LATE) throw new Error(`no session id in ${BOUND_MS} ms`)
  const r: any = await runTool($, admitArgv(who), { stdin: JSON.stringify(fields), timeoutMs: ADMIT_MS })
  if (Number(r?.exitCode) !== 0) {
    await say(`admission: admit: exit ${r?.exitCode}: ${String(r?.stderr ?? '').trim()}`)
    return
  }
  let a: any = null
  try { a = JSON.parse(String(r?.stdout ?? '')) } catch { a = null }
  const text = str(a?.text)
  await say(`admission: admit ${str(a?.verdict) ?? 'unreadable'} (${str(a?.mode) ?? '?'}, peak `
    + `${num(a?.peak) ?? '-'})${text ? `: ${text}` : ''}`)
}

async function admit($: EngineInterface, fields: Record<string, unknown>): Promise<void> {
  const say = async (line: string): Promise<void> => {
    try { await within($, () => $.ui.log(line.slice(0, 300), DEBUG)) } catch { /* nothing */ }
  }
  try {
    const r = await within($, () => admitCall($, fields, say), ADMIT_MS)
    if (r === LATE) await say(`admission: admit: no answer in ${ADMIT_MS} ms`)
  } catch (err: any) { await say(`admission: admit: ${String(err?.message ?? err)}`) }
}

// The usage read before `next`, bounded: a late or refused read is no reading.
async function usageNow($: EngineInterface): Promise<any> {
  try { const u = await within($, () => $.session.usage()); return u === LATE ? null : u } catch { return null }
}

// ---- The measure (design/mod-r1.md §2 row M2, §6 S2; packet M2): it records. ----
// Every session.measure hands the engine's figures to `agentik-session measure record`
// (5 s), which writes measure.json beside meter.json; `status` and `doctor` print the drift.
// What decides reads its context.window alone (design/window-r1.md §2), in Python: this module
// only carries the figure. Only the four figures are sent, never a message's text.
const measureArgv = (id: unknown): string[] =>
  [TOOL, 'measure', 'record', '--session', String(id)]

const measureFields = (e: unknown): Record<string, unknown> => {
  const x: any = e
  const c: any = x?.context && typeof x.context === 'object' ? x.context : null
  return {
    context: c ? { tokens: num(c.tokens), window: num(c.window), percent: num(c.percent) } : null,
    rateLimits: limits(x?.rateLimits),
    cost: x?.cost && typeof x.cost === 'object' ? { usd: num(x.cost.usd) } : null,
    changed: list(x?.changed).map(str),
  }
}

// One measure call; it never throws: a non-zero exit, a rejection or a late answer is one
// debug line, and the id read, the call and the log are each bounded.
async function measured($: EngineInterface, e: unknown): Promise<void> {
  const say = async (line: string): Promise<void> => {
    try { await within($, () => $.ui.log(line.slice(0, 300), DEBUG)) } catch { /* nothing */ }
  }
  try {
    const who = await within($, () => $.session.id())
    if (who === LATE) throw new Error(`no session id in ${BOUND_MS} ms`)
    const r: any = await within($, () => runTool($, measureArgv(who),
      { stdin: JSON.stringify(measureFields(e)), timeoutMs: LIMIT_MS }), LIMIT_MS + BOUND_MS)
    if (r === LATE) throw new Error(`no answer in ${LIMIT_MS + BOUND_MS} ms`)
    if (Number(r?.exitCode) !== 0) await say(`measure: record: exit ${r?.exitCode}: ${String(r?.stderr ?? '').trim()}`)
  } catch (err: any) { await say(`measure: record: ${String(err?.message ?? err)}`) }
}

// ---- The band ----
// The session's id and directory live here, not in $.state (no declared state contract);
// session.start sets them afresh, at a session's start and at every reload of the module.
let sid = ''
let dir = ''
let lanes = ''           // the API lane's live folder for this session, as `mod start` prints it
let tries = 0
let legacyEnabled = false

// ---- The draft (packet sd1-draft-hold) ----
// D1: `draft.json`, `{at, length, text}`, `at` in epoch seconds as activity.json's, in the
// session's folder (0700, the classic hooks' make): written from the box at most once a
// second while typing, the last edit of a burst by one trailing write, always on the edit
// that empties it; removed at a submit. D3: a chain's successor fills its box from the
// predecessor's file, which `mod start` names, once, where it holds text and is under a day.
// Fix of review 1: the hooks never wait on the disk (F2): each box event takes the next
// number and puts its disk call on one serial chain, after `next` has answered, and returns;
// a call whose number is no longer the last is a no-op, so no write lands after a submit or a
// clear (F1), and a throttled write waiting for its second dies with the next event.
const DRAFT = 'draft.json'
const DRAFT_EVERY_MS = 1000
const DRAFT_DAY_MS = 86400 * 1000
export const DRAFT_RESTORED = 'session: your unsent prompt from the last sitting is back in the box'
// sw11b: a disk call's folder is the one at the event, never the one at its turn (n636); and a
// clear that a throttled keystroke superseded is written at once (n637).
let draftAt = -Infinity  // the last write's time, ms
let draftLen = 0         // and its length: an empty box writes only over text
let draftSeq = 0         // the last box event's number; a disk call of an older one is a no-op
let draftNext: { seq: number, text: string, at: string } | null = null   // a throttled edit and its folder (B1), for the trailing write
let draftFlushing = false
let draftChain: Promise<void> = Promise.resolve()   // the disk calls, one at a time, in order
let draftFrom = ''       // the predecessor's draft.json, while it waits to be restored
let draftMade = false    // the file this session wrote is private already (since its last remove)
let heldAt = ''          // the chain home's held.json, as `mod start` prints it in a chain
let draftTries = 0
let draftOwed = false    // a clear was superseded before its write: the next throttled edit writes it

// One disk call after the ones before it; its fault is swallowed and never stops the next.
function draftQueue(op: () => Promise<void>): void {
  draftChain = draftChain.then(op).catch(() => { /* the next event writes */ })
}

async function draftWrite($: EngineInterface, seq: number, text: string, at: string): Promise<void> {
  // Review 1's B3: a clear overtaken here is owed, as one overtaken before its write (n637).
  const owe = (): void => { if (text === '' && draftLen > 0) draftOwed = true }
  if (!at || seq !== draftSeq) return owe()
  const now = Number(await $.clock.now())
  if (seq !== draftSeq) return owe()        // a later event spoke while the clock answered
  draftAt = now
  draftLen = text.length
  draftOwed = false
  await $.fs.write(`${at}/${DRAFT}`, JSON.stringify({ at: now / 1000, length: text.length, text }) + '\n')
  // Fix of review 1, O: D1's 0600. The engine's write takes no mode, so the file one makes is
  // narrowed by `mod private`, once a file, after its write and never waited on.
  if (!draftMade && sid) {
    draftMade = true
    void runTool($, [TOOL, 'mod', 'private', '--session', sid], { timeoutMs: EVERY_MS })
      .catch(() => { draftMade = false })
  }
}

// Fix of review 1, O: the launcher's hold for a draft is said in its chain's held.json
// (S37 ruling 2), never the terminal; the band names it where it names this session.
export const heldWord = (held: string | null, session: string): string | null => {
  let d: any = null
  try { d = held === null ? null : obj(JSON.parse(held)) } catch { d = null }
  return session && d && d.reason === 'draft' && d.session === session ? 'respawn held: draft' : null
}

// A box event: takes the next number at once, before any await, and queues its call.
function draftSaw($: EngineInterface, text: unknown): void {
  if (typeof text !== 'string' || !dir) return
  const seq = ++draftSeq
  const at = dir
  draftNext = null
  draftQueue(async () => {
    const owe = (): void => { if (text.length === 0 && draftLen > 0) draftOwed = true }
    if (seq !== draftSeq) return owe()
    if (text.length === 0 && draftLen === 0) return
    const now = Number(await $.clock.now())
    if (seq !== draftSeq) return owe()
    if (text.length === 0 || !(now - draftAt < DRAFT_EVERY_MS)) return draftWrite($, seq, text, at)
    if (draftOwed) await draftWrite($, seq, '', at)   // n637: the superseded clear, now
    if (seq !== draftSeq) return
    draftNext = { seq, text, at }
    if (draftFlushing) return
    draftFlushing = true
    const wait = Math.max(0, DRAFT_EVERY_MS - (now - draftAt))
    void (async () => {
      try { await $.clock.sleep(wait) } catch { /* the next edit writes */ } finally { draftFlushing = false }
      const last = draftNext
      draftNext = null
      if (last !== null) draftQueue(() => draftWrite($, last.seq, last.text, last.at))   // B1: its own folder
    })()
  })
}

// A submit: the next number, so no write queued or throttled before it lands; then the remove.
function draftGone($: EngineInterface): void {
  draftSeq += 1
  draftNext = null
  const at = dir                            // n636: this session's file, whatever starts after
  draftQueue(async () => {
    if (at === dir) {
      draftLen = 0
      draftAt = -Infinity
      draftMade = false
      draftOwed = false
    }
    if (at) await $.fs.remove(`${at}/${DRAFT}`)
  })
}

// D3: one try a tick while the box cannot take it or holds the person's own text, up to
// MAX_TRIES; an empty, unreadable or old file is left where it is and never tried again.
async function restore($: EngineInterface): Promise<void> {
  const path = draftFrom
  if (!path) return
  draftTries += 1
  if (draftTries > MAX_TRIES) { draftFrom = ''; return }
  let d: any = null
  try { d = JSON.parse(String(await $.fs.read(path))) } catch { d = null }
  const text = typeof d?.text === 'string' ? d.text : ''
  const at = num(d?.at)
  const length = num(d?.length)
  const now = Number(await $.clock.now())
  if (!text || length === null || length <= 0 || at === null || !(now - at * 1000 <= DRAFT_DAY_MS)) {
    draftFrom = ''
    return
  }
  let box = ''
  try { box = String((await $.prompt.read())?.text ?? '') } catch { box = '' }
  if (box) return
  const f: any = await $.prompt.fill({ text, mode: 'replace' })
  if (f?.isFilled !== true) return
  draftFrom = ''
  try { $.ui.toast(DRAFT_RESTORED) } catch { /* the box holds it either way */ }
  await $.fs.remove(path)
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const r = await next(e)
    dir = ''
    lanes = ''
    tries = 0
    legacyEnabled = false
    draftFrom = ''
    draftSeq += 1                     // a call queued before this start is a no-op
    draftMade = false
    heldAt = ''
    draftFlushing = false
    draftNext = null
    draftTries = 0
    draftLen = 0
    draftAt = -Infinity
    draftOwed = false
    try {
      try {
        legacyEnabled = String((await $.env.get('AGENTIK_LEGACY_ABOVE_PROMPT')) ?? '') === '1'
      } catch { legacyEnabled = false }
      try { sid = String(await $.session.id()) } catch { sid = '' }
      // The classic SessionStart hook may make the session dir after this hook has run (fix
      // round 1): a failed `mod start` leaves dir unknown, and each 5 s tick tries again.
      const start = async (): Promise<void> => {
        if (dir || !sid || tries >= MAX_TRIES) return
        tries += 1
        try {
          const p: any = await runTool($, [TOOL, 'mod', 'start', '--session', sid],
            { timeoutMs: EVERY_MS })
          const out = JSON.parse(String(p?.stdout ?? ''))
          dir = String(out.dir ?? '')
          lanes = typeof out.api === 'string' && out.api.startsWith('/') ? out.api : ''
          heldAt = typeof out.held === 'string' && out.held.startsWith('/') ? out.held : ''
          if (dir && typeof out.draft === 'string' && out.draft.startsWith('/')) draftFrom = out.draft
        } catch { dir = ''; lanes = '' }
      }
      const fill = async (): Promise<void> => {
        try { await restore($) } catch { /* the next tick */ }
      }
      await start()
      await fill()
      await $.ui.invalidate('ui.render')
      void (async () => {
        for (;;) {
          // A refused sleep ends the loop: nothing is left to pace on, and a clock that refuses
          // at once would spin. A refused redraw does not: the next tick tries again (S50).
          try { await $.clock.sleep(EVERY_MS) } catch { return }
          try { await start(); await fill(); await $.ui.invalidate('ui.render') } catch { /* the next tick */ }
        }
      })()
    } catch { /* the band's failure skips neither admission's part nor the answer */ }
    try { await admitStart($, e) } catch { /* admission never throws; nor does this */ }
    return r
  })
  on('turn.complete', async ($, e, next) => {
    const r = await next(e)
    try {
      if (!dir && sid && tries < MAX_TRIES) {
        tries += 1
        try {
          const p: any = await runTool($, [TOOL, 'mod', 'start', '--session', sid],
            { timeoutMs: EVERY_MS })
          const out = JSON.parse(String(p?.stdout ?? ''))
          dir = String(out.dir ?? '')
          lanes = typeof out.api === 'string' && out.api.startsWith('/') ? out.api : ''
          heldAt = typeof out.held === 'string' && out.held.startsWith('/') ? out.held : ''
        } catch { dir = ''; lanes = '' }
      }
      await $.ui.invalidate('ui.render')
    } catch { /* the band's failure skips neither admission's part nor the answer */ }
    try { await admitDone($, e) } catch { /* admission never throws; nor does this */ }
    return r
  })
  // Two lines, the session's and admission's, in one column (packet S27b ruling 3). While a
  // survey holds the band it draws neither and gives what `next` gives; otherwise it adds
  // to that: another mod's tree is kept under the two, and only core's own (an `engine`
  // ref, which draws nothing here without a survey) is left out, as M1's band left it.
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (!legacyEnabled) return next(e)
    const props: any = (e as any).props ?? {}
    if (props.hasSurvey === true) return next(e)
    let below: any = null
    try { below = await next(e) } catch { below = null }
    const columns = Number(props.bodyColumns ?? 0)
    const rows: any[] = []
    if (!dir) rows.push(paint(NO_METER, columns))
    else {
      let meter: string | null = null
      let band: string | null = null
      try { meter = String(await $.fs.read(`${dir}/meter.json`)) } catch { meter = null }
      const read = async (path: string): Promise<string | null> => {
        try { return String(await $.fs.read(path)) } catch { return null }
      }
      // A folder's names; null where it cannot be listed.
      const names = async (path: string): Promise<string[] | null> => {
        try { return list(await $.fs.list(path)).map((e: any) => String(e?.name)) } catch { return null }
      }
      const marker = await read(`${dir}/respawn.json`)
      let held = heldAt ? await read(heldAt) : null
      // A refused read is one error, absent or unreadable: the home's names tell them apart, and
      // '' is a held.json that is there and says nothing (review 1, note 7).
      const [, home, base] = /^(.*)\/([^/]+)$/.exec(heldAt) ?? ['', '', '']
      if (marker !== null && heldAt && held === null && (await names(home))?.includes(base)) held = ''
      const limited = await read(`${dir}/limited.json`)
      const ended = marker !== null || limited !== null ? await read(`${dir}/turn-ended.json`) : null
      // A helper's calls and parks, listed before the stamp is read, as the launcher reads them.
      let open: boolean | null = null
      const inside = marker !== null && heldAt ? await names(dir) : null
      if (inside !== null) {
        open = false
        for (const name of ['calls', 'parked']) {
          if (!inside.includes(name)) continue
          const got = await names(`${dir}/${name}`)
          if (got === null) { open = null; break }
          if (got.some(n => !n.startsWith('.'))) { open = true; break }
        }
      }
      const of = (name: string): Promise<string | null> | null => (marker === null ? null : read(`${dir}/${name}`))
      const files: RespawnFiles = { marker, held, ended, confirm: await of('respawn-main.json'),
        activity: await of('activity.json'), first: await of('respawn-first.json'),
        helper: await of('helper-activity.json'), open,
        guards: marker !== null && heldAt ? await read(`${home}/guards.json`) : null }
      let measure: string | null = null    // S41: the engine's window, display only
      try { measure = String(await $.fs.read(`${dir}/measure.json`)) } catch { measure = null }
      const at = bandPath(dir)
      if (at) { try { band = String(await $.fs.read(at)) } catch { band = null } }
      const now = Number(await $.clock.now())
      const sid = /\/sessions\/([^/]+)\/?$/.exec(dir)?.[1] ?? ''
      const part = respawnPart(files, sid, now)                              // cd1: the countdown
      const said = bandLine(meter, part?.word ?? false, now, limited, ended, measure, part?.counted ?? false, columns)
      rows.push(paint(said, columns, part && [said.lastIndexOf(part.word), part.word.length, part.color]))
      const api = lanes ? await apiRecords($, lanes) : []
      const spend = lanes ? await apiSpend($, lanes) : null                   // sb1-band-dollars
      const line = admissionLine(band, now, sid, api, subCount(band, sid), spend)   // al15c: the owner's form
      if (line !== null) rows.push(paint(line, columns, weekPaint(line)))
    }
    if (below && typeof below === 'object' && below.type !== 'engine') rows.push(below)
    return { type: 'Box', props: { flexDirection: 'column' }, children: rows }
  })

  // ---- The draft's three hooks (sd1-draft-hold D1): `next` first, every fault swallowed ----
  on('prompt.edit', async ($, e, next) => {
    const r: any = await next(e)
    try { draftSaw($, r?.text) } catch { /* the box is the engine's either way */ }
    return r
  })
  on('prompt.change', async ($, e, next) => {
    const r = await next(e)
    try { draftSaw($, (e as any)?.text) } catch { /* as above */ }
    return r
  })
  on('prompt.submit', async ($, e, next) => {
    const r = await next(e)
    try {
      if ((e as any)?.origin?.kind !== 'plugin') draftGone($)   // another plugin's send leaves the box
    } catch { /* as above */ }
    return r
  })

  // ---- Admission's other four hooks (above: its part of session.start and turn.complete) ----
  // session.measure carries the measure's part too (packet M2): every measure is recorded,
  // and admission's reading only when a window moved. The two run side by side after `next`,
  // each raced against its bound and caught, so neither waits on or skips the other.
  on('session.measure', async ($, e, next) => {
    const r = await next(e)
    const parts: Array<() => Promise<void>> = [() => measured($, e)]
    if (list((e as any)?.changed).includes('rateLimits')) {
      parts.push(() => record($, { kind: 'reading', rateLimits: limits((e as any).rateLimits) }))
    }
    await Promise.all(parts.map(async part => {
      try { await within($, part, LIMIT_MS + 2 * BOUND_MS) } catch { /* each part never throws */ }
    }))
    return r
  })
  // agentId comes from the spawn's result, so the spawn is recorded after `next`; a usage
  // read past its bound records the spawn without readings. A spawn refused beneath started
  // nothing (next's answer has no model), so it is not recorded (fix round 1, F1).
  // Packet S26: the spawn is admitted (observed) before `next`, from the same usage read.
  on('agent.spawn', async ($, e, next) => {
    const x: any = e
    const usage: any = await usageNow($)
    await admit($, {
      subagentType: str(x.subagentType), model: str(x.model), parentModel: str(x.parentModel),
      background: bool(x.background), fork: bool(x.fork), tool_use_id: str(x.tool_use_id),
      rateLimits: limits(usage?.rateLimits), resume: false,
    })
    const r: any = await next(e)
    if (str(r?.model) === null) return r
    await record($, {
      kind: 'spawn', subagentType: str(x.subagentType), model: str(x.model),
      parentModel: str(x.parentModel), background: bool(x.background), fork: bool(x.fork),
      description: str(x.description), tool_use_id: str(x.tool_use_id), agentId: str(r?.agentId),
      context: usage?.context ? { tokens: num(usage.context.tokens),
        window: num(usage.context.window), percent: num(usage.context.percent) } : null,
      rateLimits: limits(usage?.rateLimits),
    })
    return r
  }).catch(($, e, next) => next(e))
  // A resume reaches a helper through SendMessage and raises no agent.spawn: its target only.
  // Packet S26: it is admitted (observed) before `next` with `resume: true`, the call's id and
  // the window's readings only (the message is never sent).
  on('tool.call', { tool: 'SendMessage' }, async ($, e, next) => {
    const usage: any = await usageNow($)
    await admit($, { subagentType: null, model: null, parentModel: null, background: null,
      fork: null, tool_use_id: str((e as any).tool_use_id), rateLimits: limits(usage?.rateLimits),
      resume: true })
    const r = await next(e)
    await record($, { kind: 'resume', to: str((e as any).to) })
    return r
  }).catch(($, e, next) => next(e))
  // The end runs first, inside session.end's one short bound, under the ending session's
  // id (a /clear goes on under another); the tool sweeps its open spawns in the same lock.
  on('session.end', async ($, e, next) => {
    const left = Number((next as any).budget?.remainingMs)
    const ms = Number.isFinite(left) && left > 0 ? Math.min(LIMIT_MS, left) : LIMIT_MS
    await record($, { kind: 'end', reason: str((e as any).reason) }, str((e as any).sessionId), ms)
    return next(e)
  })
}
