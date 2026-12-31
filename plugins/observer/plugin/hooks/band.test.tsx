// The band's offline tests (band-r1 §6 lines 7 to 10, F5 to F7; slice 5 ruling 2b), run by
// `claude plugin test plugin` (`make modtest`), which runs no model: the environment, the
// files and the clock are faked, each test on the terminal and the desktop surface.
import { test, expect, mock } from 'claude-code/testing'

import fixture from './fixtures/headline.mjs'

const HEADLINE = JSON.stringify(fixture.headline)
const BAND_LINE = fixture.band
const AT_MS = fixture.headline.at * 1000
const HOME = '/home/someone'
const STATE = '/state/obs'
const FILE = `${STATE}/headline.json`
const LINE = fixture.headline.line
const ENGINE = { type: 'engine', ref: 0 }
const SURFACES = ['terminal', 'desktop'] as const

type Surface = typeof SURFACES[number]
type Node = { type: string; props?: { dimColor?: boolean }; children?: Tree }
type Tree = Node | Tree[] | string | number | boolean | null | undefined
interface Host {
  session: { start(event: { cwd: string; surface: Surface; isInteractive: boolean }): Promise<unknown> }
  ui: { render(event: { component: 'AbovePrompt'; surface: Surface; props: Record<string, unknown> }): Promise<Node> }
}
type On = Parameters<typeof mock.env>[0]

const texts = (n: Tree): string[] =>
  n == null || typeof n === 'boolean' ? []
    : typeof n === 'string' || typeof n === 'number' ? [String(n)]
      : Array.isArray(n) ? n.flatMap(texts)
        : n.type === 'Text' ? [texts(n.children).join('')]
          : texts(n.children)

const texted = (n: Tree): Node[] =>
  n == null || typeof n !== 'object' ? [] : Array.isArray(n) ? n.flatMap(texted)
    : n.type === 'Text' ? [n] : texted(n.children)

type Setup = { ageS?: number; files?: Record<string, string>; env?: Record<string, string>;
  interactive?: boolean; beneath?: Node; legacy?: boolean }

const start = async ($: Host, on: On, surface: Surface, o: Setup = {}) => {
  const files = o.files ?? { [FILE]: HEADLINE }
  const reads: string[] = []
  const baseEnv = o.env ?? { AGENTIK_OBSERVER_STATE: STATE, HOME }
  const env = o.legacy === false ? baseEnv : { AGENTIK_LEGACY_ABOVE_PROMPT: '1', ...baseEnv }
  mock.env(on, env)
  const clock = mock.clock(on, { now: AT_MS + (o.ageS ?? 60) * 1000 })
  on('fs.read', ($$, e) => {
    reads.push(e.path)
    if (!(e.path in files)) throw new Error(`ENOENT ${e.path}`)
    return { value: files[e.path] }
  })
  on('session.start', ($$, e) => ({ cwd: e.cwd }))
  if (o.beneath !== undefined) on('ui.render', () => o.beneath)
  await $.session.start({ cwd: '/work/alpha', surface, isInteractive: o.interactive ?? true })
  await clock.settle()
  const draw = (hasSurvey = false, columns = 200) => $.ui.render({ component: 'AbovePrompt', surface,
    props: { hasSurvey, isWorking: false, maxRows: 10, bodyColumns: columns, scroll: { offset: 0, bodyRows: 3 } } })
  return { clock, reads, files, draw }
}

const row = async (s: { draw: () => Promise<Node> }): Promise<string> => texts(await s.draw())[0]

// Nothing drawn: the engine's own node alone, with no text of the band's. Its `ref` is the
// engine's to number (the props it holds for that drawing), so no test pins it.
const nothing = (tree: Node): void => {
  expect(tree?.type).toBe('engine')
  expect(texts(tree)).toEqual([])
}

const aged = (fields: Record<string, unknown>) => JSON.stringify({ ...fixture.headline, ...fields })

for (const surface of SURFACES) {
  for (const fields of [{ waits: 'true' }, { writer: 1 }, { writer: 'unknown' }, { fresh_s: -1 }]) {
    test(`invalid ${JSON.stringify(fields)} is unreadable (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
      const s = await start($, on, surface, { files: { [FILE]: aged(fields) } })
      expect(await row(s)).toBe('Observer: headline.json unreadable')
    })
  }

  test(`one column fits only an ellipsis (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const s = await start($, on, surface)
    expect(texts(await s.draw(false, 1))).toEqual(['…'])
  })

  test(`ending the session stops reads (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    on('session.end', ($$, e) => ({ sessionId: e.sessionId }))
    const s = await start($, on, surface)
    await $.session.end({ reason: 'exit', sessionId: 's', resume: { id: 's' } })
    await s.clock.advance(60_000)
    expect(s.reads).toEqual([FILE])
  })

  test(`60 s old: Observer: and the line, the twin's BAND_LINE (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const s = await start($, on, surface)
    expect(await row(s)).toBe(BAND_LINE)
    expect(texted(await s.draw())[0].props?.dimColor).toBe(false)
  })

  test(`150 s old: its age in minutes (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    expect(await row(await start($, on, surface, { ageS: 150 }))).toBe(`Observer (2 min ago): ${LINE}`)
  })

  test(`181 s old with fresh_s 180: stale, dim (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const s = await start($, on, surface, { ageS: 181 })
    expect(await row(s)).toBe('Observer (3 min ago): stale; is watch running?')
    expect(texted(await s.draw())[0].props?.dimColor).toBe(true)
  })

  test(`25 h old, or no file: nothing drawn (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    nothing(await (await start($, on, surface, { ageS: 25 * 3600, beneath: ENGINE })).draw())
  })

  test(`no file: nothing drawn (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const s = await start($, on, surface, { files: {}, beneath: ENGINE })
    nothing(await s.draw())
    expect(s.reads).toEqual([FILE])
  })

  test(`not JSON, v 2, 5000 characters: unreadable (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const files: Record<string, string> = { [FILE]: '{not json' }
    const s = await start($, on, surface, { files })
    expect(await row(s)).toBe('Observer: headline.json unreadable')
    for (const text of [aged({ v: 2 }), aged({ line: 'x'.repeat(5000) })]) {
      files[FILE] = HEADLINE
      await s.clock.advance(30_000)
      expect(await row(s)).not.toBe('Observer: headline.json unreadable')
      files[FILE] = text
      await s.clock.advance(30_000)
      expect(await row(s)).toBe('Observer: headline.json unreadable')
    }
  })

  test(`a key missing: unreadable (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const { waits, ...rest } = fixture.headline
    void waits
    expect(await row(await start($, on, surface, { files: { [FILE]: JSON.stringify(rest) } })))
      .toBe('Observer: headline.json unreadable')
  })

  test(`at or fresh_s null, or at a string: unreadable (slice-5 review) (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const files: Record<string, string> = { [FILE]: aged({ at: null }) }
    const s = await start($, on, surface, { files })
    expect(await row(s)).toBe('Observer: headline.json unreadable')
    for (const text of [aged({ fresh_s: null }), aged({ at: String(AT_MS / 1000) })]) {
      files[FILE] = HEADLINE
      await s.clock.advance(30_000)
      expect(await row(s)).not.toBe('Observer: headline.json unreadable')
      files[FILE] = text
      await s.clock.advance(30_000)
      expect(await row(s)).toBe('Observer: headline.json unreadable')
    }
  })

  test(`an age below -60 s: unreadable; -30 s: drawn (F6) (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    expect(await row(await start($, on, surface, { ageS: -61 }))).toBe('Observer: headline.json unreadable')
  })

  test(`an age of -30 s draws the line (F6) (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    expect(await row(await start($, on, surface, { ageS: -30 }))).toBe(BAND_LINE)
  })

  test(`a survey: the band yields (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const beneath = { type: 'Text', props: {}, children: ['survey'] }
    const s = await start($, on, surface, { beneath })
    const tree = await s.draw(true)
    expect(tree).toMatchObject(beneath)
    expect(texts(tree)).toEqual(['survey'])
  })

  test(`the file changed, 30 s on: the new line; one read per period, none per render (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const s = await start($, on, surface)
    expect(await row(s)).toBe(BAND_LINE)
    await s.draw()
    s.files[FILE] = aged({ line: '3 sessions; nothing waits on you', waits: false, at: 1792152030 })
    expect(s.reads).toHaveLength(1)
    await s.clock.advance(30_000)
    expect(await row(s)).toBe('Observer: 3 sessions; nothing waits on you')
    await s.draw()
    expect(s.reads).toHaveLength(2)
  })

  test(`a Text drawn beneath follows the band's row (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const s = await start($, on, surface, { beneath: { type: 'Text', props: {}, children: ['beneath'] } })
    expect(texts(await s.draw())).toEqual([BAND_LINE, 'beneath'])
  })

  test(`the engine's own beneath: the row alone (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const s = await start($, on, surface, { beneath: ENGINE })
    const tree = await s.draw()
    expect(texts(tree)).toEqual([BAND_LINE])
    expect(JSON.stringify(tree)).not.toContain('"engine"')
  })

  test(`the line fits bodyColumns (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const s = await start($, on, surface)
    expect(texts(await s.draw(false, 40))[0]).toBe(BAND_LINE.slice(0, 39) + '…')
  })

  test(`the path: the override, XDG_STATE_HOME, HOME, and ~/ expanded (F5) (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const want = `${HOME}/obs/headline.json`
    const s = await start($, on, surface, { env: { AGENTIK_OBSERVER_STATE: '~/obs', HOME }, files: { [want]: HEADLINE } })
    expect(s.reads).toEqual([want])
    expect(await row(s)).toBe(BAND_LINE)
  })

  test(`the path: XDG_STATE_HOME, then ~/ in it (F5) (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const s = await start($, on, surface, { env: { XDG_STATE_HOME: '~/xdg', HOME }, files: {} })
    expect(s.reads).toEqual([`${HOME}/xdg/agentik-observer/headline.json`])
  })

  test(`the path: XDG_STATE_HOME absolute (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const s = await start($, on, surface, { env: { XDG_STATE_HOME: '/xdg', HOME }, files: {} })
    expect(s.reads).toEqual(['/xdg/agentik-observer/headline.json'])
  })

  test(`the path: HOME alone (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const s = await start($, on, surface, { env: { HOME }, files: {} })
    expect(s.reads).toEqual([`${HOME}/.local/state/agentik-observer/headline.json`])
  })

  test(`not interactive: no timer, no read, nothing drawn (F7) (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const s = await start($, on, surface, { interactive: false, beneath: ENGINE })
    await s.clock.advance(90_000)
    expect(s.reads).toEqual([])
    nothing(await s.draw())
  })

  test(`retired by default without AGENTIK_LEGACY_ABOVE_PROMPT=1: no read, nothing drawn (${surface})`, { timeoutMs: 1000 }, async ($, on) => {
    const s = await start($, on, surface, { legacy: false, beneath: ENGINE })
    await s.clock.advance(90_000)
    expect(s.reads).toEqual([])
    nothing(await s.draw())
  })
}
