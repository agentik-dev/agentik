// Exercise the compiled hook with deferred replies, including callbacks already
// dequeued at cancellation time. The engine's modtest covers the real surfaces.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createRequire } from 'node:module'
import fixture from '../plugin/hooks/fixtures/headline.mjs'
const { register } = createRequire(import.meta.url)(process.argv[2])
const { headline } = fixture
const settle = () => new Promise(resolve => setImmediate(resolve))

function setup() {
  const handlers = {}, timers = [], reads = [], writes = []
  register((event, ...args) => {
    handlers[event] = args.at(-1)
    return { catch() {} }
  })
  const schedule = (ms, fire) => {
    const timer = { ms, fire, cancelled: false, cancel() { this.cancelled = true } }
    timers.push(timer)
    return timer
  }
  const engine = {
    clock: { now: async () => headline.at * 1000, after: schedule, every: schedule },
    env: { get: async key => key === 'AGENTIK_LEGACY_ABOVE_PROMPT' ? '1' : '/state' },
    fs: { read: () => new Promise(resolve => {
      reads.push(line => resolve(JSON.stringify({ ...headline, line })))
    }) },
    state: {
      get: async () => ({ value: writes.at(-1) }),
      set: async (_, band) => { writes.push(band) },
    },
  }
  const call = event => handlers[event](engine, { isInteractive: true }, async () => null)
  return { call, timers, reads, writes, engine, handlers }
}

test('a late timer and a pending response are inert after disposal', async () => {
  const { call, timers, reads, writes } = setup()
  await call('session.start')
  timers[0].fire()
  await settle()
  await call('session.end')
  assert.ok(timers.every(t => t.cancelled))
  timers[1].fire()
  reads[0]('late')
  await settle()
  assert.equal(reads.length, 1)
  assert.deepEqual(writes, [])
})

for (const restart of [false, true]) {
  test('newest read wins ' + (restart ? 'across restart' : 'on the same clock'), async () => {
    const { call, timers, reads, writes } = setup()
    await call('session.start')
    timers[0].fire()
    await settle()
    if (restart) {
      await call('session.start')
      assert.ok(timers[0].cancelled && timers[1].cancelled)
    }
    timers.at(-1).fire()
    await settle()
    reads[1]('new')
    await settle()
    reads[0]('old')
    await settle()
    assert.deepEqual(writes.map(w => w.text), ['Observer: new'])
  })
}

test('registrations own their timers', async () => {
  const a = setup(), b = setup()
  await a.call('session.start')
  await b.call('session.start')
  await b.call('session.end')
  assert.ok(a.timers.every(t => !t.cancelled))
})

test('the prior session stays hidden during the first pending write', async () => {
  const { call, timers, reads, engine, handlers } = setup()
  engine.ui = { resolve() { assert.fail('attempted to draw prior session') } }
  engine.state.get = async () => ({ value: { text: 'prior', waits: true } })
  let release
  engine.state.set = () => new Promise(resolve => { release = resolve })
  await call('session.start')
  timers[0].fire()
  await settle()
  reads[0]('new')
  await settle()
  assert.equal(typeof release, 'function')
  try {
    const beneath = { type: 'engine' }
    const draw = handlers['ui.render']
    assert.equal(await draw(engine, { props: {} }, async () => beneath), beneath)
  } finally {
    release()
    await settle()
  }
})

test('a restart serializes the next publication after an outstanding write', async () => {
  const { call, timers, reads, writes, engine } = setup()
  let release
  engine.state.set = async (_, band) => {
    if (band.text === 'Observer: old') await new Promise(resolve => { release = resolve })
    writes.push(band.text)
  }
  await call('session.start')
  timers[0].fire()
  await settle()
  reads[0]('old')
  await settle()
  await call('session.start')
  timers.at(-1).fire()
  await settle()
  reads[1]('new')
  await settle()
  assert.deepEqual(writes, [])
  release()
  await settle()
  assert.deepEqual(writes, ['Observer: old', 'Observer: new'])
})
