// Drive the actual registered handlers with a clock and process replies we control.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { register } from '../plugin/hooks/session.ts'

const deferred = () => {
  let resolve
  const promise = new Promise(done => { resolve = done })
  return { promise, resolve }
}
const settle = () => new Promise(resolve => setImmediate(resolve))
const ok = doc => ({ stdout: JSON.stringify(doc), exitCode: 0 })
const dir = '/state/sessions/current'
const draft = '/state/sessions/previous/draft.json'

function world() {
  const handlers = {}
  register((event, ...args) => {
    handlers[event] = args.at(-1)
    return { catch() {} }
  })
  const timers = [], invalidations = [], writes = [], fills = [], removed = []
  const engine = {
    plugin: { root: '/plugin' },
    env: { get: async () => '1' },
    session: { id: async () => 'current' },
    clock: {
      now: async () => 10000,
      sleep: ms => new Promise(resolve => { if (ms === 5000) timers.push(resolve) }),
    },
    ui: { invalidate: async event => invalidations.push(event), toast() {} },
    process: { run: async argv => argv[2] === 'start' ? engine.start() : ok({}) },
    start: () => ok({ dir }),
    fs: {
      read: async path => {
        if (path === draft) return JSON.stringify({ text: 'old', length: 3, at: 9 })
        throw new Error('missing')
      },
      remove: async path => removed.push(path),
      write: async path => writes.push(path),
    },
    prompt: {
      read: async () => ({ text: '' }),
      fill: async ({ text }) => { fills.push(text); return { isFilled: true } },
    },
  }
  const call = (event, input = {}, next = async value => value) => handlers[event](engine, input, next)
  return { call, engine, timers, invalidations, writes, fills, removed }
}

test('reload leaves one active loop and end leaves none', async () => {
  const { call, timers, invalidations } = world()
  await call('session.start')
  await call('session.start')
  timers.splice(0).forEach(wake => wake())
  await settle()
  assert.equal(invalidations.length, 3)
  assert.equal(timers.length, 1)
  await call('session.end', { sessionId: 'current' })
  timers.shift()()
  await settle()
  assert.equal(invalidations.length, 3)
  assert.equal(timers.length, 0)
})

test('a late mod response cannot replace the current folder or start a second loop', async () => {
  const { call, timers, engine, writes, fills } = world()
  const entered = deferred(), late = deferred()
  engine.start = () => { entered.resolve(); return late.promise }
  const first = call('session.start')
  await entered.promise
  engine.start = () => ok({ dir })
  await call('session.start')
  late.resolve(ok({ dir: '/old', draft }))
  await first
  await call('prompt.change', { text: 'new' })
  await settle()
  assert.deepEqual(writes, [dir + '/draft.json'])
  assert.deepEqual(fills, [])
  assert.equal(timers.length, 1)
})

test('turn completion can recover the predecessor draft', async () => {
  const { call, engine, fills, removed } = world()
  engine.start = () => ({ exitCode: 1, stdout: '' })
  await call('session.start')
  engine.start = () => ok({ dir, draft })
  await call('turn.complete')
  assert.deepEqual(fills, ['old'])
  assert.deepEqual(removed, [draft])
})

test('end during a prompt read cancels restoration', async () => {
  const { call, engine, fills, removed, timers } = world()
  const entered = deferred(), late = deferred()
  engine.start = () => ok({ dir, draft })
  engine.prompt.read = () => { entered.resolve(); return late.promise }
  const starting = call('session.start')
  await entered.promise
  await call('session.end', { sessionId: 'current' })
  late.resolve({ text: '' })
  await starting
  assert.deepEqual([fills, removed, timers], [[], [], []])
})

test('render interrupted by reload returns only the underlying tree', async () => {
  const { call, engine } = world()
  const entered = deferred(), late = deferred()
  await call('session.start')
  engine.fs.read = () => { entered.resolve(); return late.promise }
  const below = { type: 'Box' }
  const render = call('ui.render', { props: {} }, async () => below)
  await entered.promise
  await call('session.start')
  late.resolve('{}')
  assert.equal(await render, below)
})

test('a turn interrupted during redraw cannot report a helper to the next session', async () => {
  const { call, engine } = world()
  const entered = deferred(), redraw = deferred()
  await call('session.start')
  engine.ui.invalidate = () => { entered.resolve(); return redraw.promise }
  const previous = call('turn.complete', { agentId: 'old-helper' })
  await entered.promise
  engine.session.id = async () => 'successor'
  engine.ui.invalidate = async () => {}
  await call('session.start')
  const calls = []
  engine.process.run = async argv => { calls.push(argv); return ok({}) }
  redraw.resolve()
  await previous
  assert.deepEqual(calls, [])
  await call('turn.complete', { agentId: 'current-helper' })
  assert.equal(calls.length, 1)
  assert.ok(calls[0].includes('successor'))
})
