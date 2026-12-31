// Inspect the local build with external requests blocked in every context.
import assert from 'node:assert/strict';
import { withBrowser, waitForMermaid } from '../scripts/lib/site.mjs';

await withBrowser(async ({ url }, chrome) => {
  for (const colorScheme of ['light', 'dark']) {
    for (const width of [390, 1280]) {
      const context = await chrome.newContext({ colorScheme, viewport: { width, height: 900 } });
      try {
        await context.route('**/*', (route) =>
          route.request().url().startsWith(url) ? route.continue() : route.abort());
        const page = await context.newPage();
        const response = await page.goto(url + 'sources/', { waitUntil: 'networkidle' });
        assert.equal(response.status(), 200);
        await waitForMermaid(page, response);
        const mount = page.locator('.gb-browse[data-page="sources"]');
        const selector = width < 960 ? '.gb-cards' : 'table';
        await mount.locator(selector).first().waitFor({ state: 'visible', timeout: 10000 });
        if (width < 960) {
          const first = await mount.locator('.gb-cards > *').first().elementHandle();
          await mount.locator('.ak-more button').click();
          assert.ok(await first.evaluate((node) => node.isConnected));
          const cards = mount.locator('.gb-cards > *');
          assert.equal(await cards.count(), 60);
          assert.ok(await cards.nth(30).evaluate((node) => node.contains(document.activeElement)));
        }
        await page.locator('.ak-static-toggle button').click();
        await page.locator('.ak-static-list').waitFor({ state: 'visible' });
        // A failed browse request must leave the original text accessible.
        await page.route('**/assets/data/sources.json', (route) => route.abort());
        await page.reload({ waitUntil: 'networkidle' });
        assert.ok(await page.locator('.ak-static-list').isVisible());
        assert.equal(await page.locator('.ak-static-toggle').count(), 0);
        console.log('sources view', colorScheme, width);
      } finally {
        await context.close();
      }
    }
  }
});
