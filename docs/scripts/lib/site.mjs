// site.mjs: serve the built site/ under the deploy prefix, list its pages, and
// launch Chromium for the shots, a11y and links checks. Node stdlib only.
import { createServer } from 'node:http';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { readFile, stat } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { extname, join, relative, resolve, sep } from 'node:path';

export const ROOT = resolve(fileURLToPath(new URL('../..', import.meta.url)));
export const SITE = join(ROOT, 'site');
export const CACHE = join(ROOT, '.cache');
// The path GitHub Pages serves the site under (mkdocs.yml site_url).
const config = readFileSync(join(ROOT, 'mkdocs.yml'), 'utf8');
const url = config.match(/^site_url:\s*['"]?(https?:\/\/[^\s'"]+)['"]?\s*$/m);
if (!url) throw new Error('Expected an absolute site_url in mkdocs.yml');
export const SITE_URL = url[1].replace(/\/?$/, '/');
export const PREFIX = new URL(SITE_URL).pathname;

const TYPES = {
  '.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'text/javascript',
  '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png',
  '.ico': 'image/x-icon', '.woff2': 'font/woff2', '.xml': 'application/xml',
  '.txt': 'text/plain; charset=utf-8', '.webmanifest': 'application/manifest+json',
};

// Serve site/ at http://127.0.0.1:<port>/agentik-site/, with site/404.html
// for a missing path, as GitHub Pages does. Resolves to { url, close }.
export function serve(root = SITE) {
  root = resolve(root);
  if (!existsSync(join(root, 'index.html'))) {
    throw new Error('site/ is not built: run `make site` first');
  }
  const server = createServer(async (req, res) => {
    const reply = (status, body = '', headers = {}) => {
      res.writeHead(status, headers);
      res.end(body);
    };
    let path;
    try {
      path = decodeURIComponent(new URL(req.url, 'http://localhost').pathname);
    } catch {
      return reply(400);
    }
    if (/[\x00-\x1f\x7f]/.test(path)) return reply(400);
    if (!path.startsWith(PREFIX)) return reply(302, '', { Location: PREFIX });
    let file = resolve(root, '.' + sep + path.slice(PREFIX.length));
    if (file !== root && !file.startsWith(root + sep)) return reply(403);
    try {
      if ((await stat(file)).isDirectory()) {
        if (!path.endsWith('/')) return reply(301, '', { Location: encodeURI(path + '/') });
        file = join(file, 'index.html');
      }
      const body = await readFile(file);
      reply(200, body, { 'Content-Type': TYPES[extname(file)] || 'application/octet-stream' });
    } catch (err) {
      if (!['ENOENT', 'ENOTDIR'].includes(err.code)) return reply(500, 'Read failed');
      const body = await readFile(join(root, '404.html')).catch(() => 'Not found');
      reply(404, body, { 'Content-Type': TYPES['.html'] });
    }
  });
  return new Promise((ok, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const url = `http://127.0.0.1:${server.address().port}${PREFIX}`;
      ok({ url, close: () => new Promise((done) => server.close(done)) });
    });
  });
}

export async function withSite(inspect, start = serve) {
  const site = await start();
  try {
    return await inspect(site);
  } finally {
    await site.close();
  }
}

export async function withBrowser(inspect, launch = browser, start = serve) {
  return withSite(async (site) => {
    const chrome = await launch();
    try {
      return await inspect(site, chrome);
    } finally {
      await chrome.close();
    }
  }, start);
}

export function widths(input = '390,768,1280,1680') {
  const values = input.split(',').map((part) => part.trim());
  if (values.some((v) => !/^\d+$/.test(v) || !Number.isSafeInteger(Number(v)) || Number(v) <= 0)) {
    throw new Error('WIDTHS must be a comma-separated list of positive integers');
  }
  return values.map(Number);
}

export async function waitForMermaid(page, response) {
  if (!response?.ok()) throw new Error(`Site navigation failed: ${page.url()}`);
  // Material temporarily removes the class while loading the renderer. Count
  // the fenced diagrams in the original page before checking the live DOM.
  const html = await response.text();
  const expected = (html.match(/<pre class="mermaid">/g) || []).length;
  await page.waitForFunction((count) => {
    const diagrams = [...document.querySelectorAll('.mermaid')];
    return diagrams.length >= count && diagrams.every((m) =>
      m.querySelector('svg') || m.shadowRoot?.querySelector('svg') ||
      m.closest('.ak-diagram[data-ak-sized]'));
  }, expected, { timeout: 10000 });
}

// Every built page as a path under the prefix ('' for the home page), sorted,
// with 404.html last. PAGES="index,journal/" narrows it to paths that start
// with one of the given prefixes ("index" means the home page).
export function pages(root = SITE, selection = process.env.PAGES) {
  const out = [];
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      const full = join(dir, name);
      const rel = relative(root, full).split(sep).join('/');
      if (statSync(full).isDirectory()) {
        if (!['assets', 'search', 'stylesheets', 'javascripts'].includes(rel)) walk(full);
      } else if (name === 'index.html') {
        out.push(rel.slice(0, -'index.html'.length));
      }
    }
  };
  walk(root);
  out.sort();
  if (existsSync(join(root, '404.html'))) out.push('404.html');
  const want = (selection || '').split(',').map((s) => s.trim()).filter(Boolean);
  if (!want.length) return out;
  return out.filter((p) => want.some((w) => (w === 'index' ? p === '' : p.startsWith(w))));
}

// A file-safe name for a page path: '' -> 'index', 'field/memory/' -> 'field-memory'.
export function slug(page) {
  return page.replace(/\/$/, '').replace(/\.html$/, '').replace(/\//g, '-') || 'index';
}

// Chromium for Playwright. The pinned Playwright's own build is used when it
// is installed; otherwise CHROMIUM, then the cloud image's /opt/pw-browsers/chromium.
export async function browser() {
  const { chromium } = await import('playwright');
  try {
    return await chromium.launch();
  } catch (err) {
    const path = process.env.CHROMIUM || '/opt/pw-browsers/chromium';
    if (!existsSync(path)) throw err;
    return chromium.launch({ executablePath: path });
  }
}
