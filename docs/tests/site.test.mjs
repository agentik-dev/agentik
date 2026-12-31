import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { pages, PREFIX, serve, slug, widths, withBrowser, withSite, waitForMermaid } from '../scripts/lib/site.mjs';

function fixture(t) {
  const dir = mkdtempSync(join(tmpdir(), 'site fixture '));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  mkdirSync(join(dir, 'journal'));
  for (const file of ['index.html', 'journal/index.html', 'a.css', 'b.json', '404.html']) {
    writeFileSync(join(dir, file), file);
  }
  return dir;
}

test('page paths and selection', (t) => {
  const root = fixture(t);
  assert.deepEqual(pages(root, ''), ['', 'journal/', '404.html']);
  assert.deepEqual(pages(root, 'index,journal/'), ['', 'journal/']);
  assert.equal(slug(''), 'index');
  assert.equal(slug('a/b/'), 'a-b');
});

for (const [path, status, expected] of [
  ['', 200, 'index.html'], ['a.css', 200, 'a.css'], ['b.json', 200, 'b.json'],
  ['journal', 301, PREFIX + 'journal/'], ['/outside', 302, PREFIX],
  ['..%2Fmissing', 403], ['%E0%A4%A', 400], ['%00', 400], ['missing', 404, '404.html'],
]) {
  test('local response ' + (path || 'home'), async (t) => {
    const root = fixture(t);
    await withSite(async ({ url }) => {
      const res = await fetch(new URL(path, url), { redirect: 'manual' });
      assert.equal(res.status, status);
      const body = await res.text();
      if (expected) assert.equal(res.headers.get('location') || body, expected);
      assert.equal((await fetch(url)).status, 200);
    }, () => serve(root));
  });
}

test('missing error page', async (t) => {
  const root = fixture(t);
  rmSync(join(root, '404.html'));
  await withSite(async ({ url }) => {
    const res = await fetch(url + 'missing');
    assert.equal(res.status, 404);
    assert.equal(await res.text(), 'Not found');
  }, () => serve(root));
});

for (const fail of ['launch', 'inspection', 'close', null]) {
  test('shutdown after ' + (fail || 'success'), async () => {
    const closed = [];
    const start = async () => ({ close() { closed.push('server'); } });
    const launch = async () => {
      if (fail === 'launch') throw new Error(fail);
      return { close() {
        closed.push('browser');
        if (fail === 'close') throw new Error(fail);
      } };
    };
    const result = withBrowser(async () => {
      if (fail === 'inspection') throw new Error(fail);
    }, launch, start);
    if (fail) await assert.rejects(result, new RegExp(fail));
    else await result;
    assert.deepEqual(closed, fail === 'launch' ? ['server'] : ['browser', 'server']);
  });
}

test('a diagram timeout fails inspection', async () => {
  await assert.rejects(waitForMermaid({ waitForFunction() { throw new Error('timeout'); } },
    { ok: () => true, text: async () => '' }), /timeout/);
});

test('positive screenshot widths', () => {
  assert.deepEqual(widths('390,1280'), [390, 1280]);
  for (const value of ['', '0', '-1', 'abc', '3.2', '1,']) assert.throws(() => widths(value), /WIDTHS/);
});

test('wait through the gap between removing the source class and drawing a diagram', async (t) => {
  const response = { ok: () => true, text: async () => '<pre class="mermaid"><code>graph LR</code></pre>' };
  const empty = () => [];
  globalThis.document = { querySelectorAll: empty };
  t.after(() => { delete globalThis.document; });
  await waitForMermaid({
    async waitForFunction(ready, expected) {
      assert.equal(ready(expected), false);
    },
  }, response);
});
