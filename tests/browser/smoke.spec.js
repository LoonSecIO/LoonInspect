const { test, expect } = require('@playwright/test');

const appName = 'Smoke Catalog.app';
const sections = [
  { label: 'Overview', path: '/', heading: 'Overview' },
  { label: 'Devices', path: '/devices', heading: 'Devices' },
  { label: 'Patch Plans', path: '/patch-plans', heading: 'Patch Plans' },
  // On a fresh installation without a vulnerability corpus, Posture opens Compliance.
  { label: 'Posture', path: '/posture/compliance', heading: 'Compliance evidence' },
  { label: 'Settings', path: '/settings/connections', heading: 'MDM Connections' },
];

let loginCookies;
let errors;
let pending;

test.beforeAll(async ({ browser }, testInfo) => {
  const email = 'browser-smoke@example.com';
  const password = process.env.SMOKE_ADMIN_PASSWORD;
  if (!password) throw new Error('Set SMOKE_ADMIN_PASSWORD for the disposable stack.');
  const auth = await browser.newContext({ baseURL: testInfo.project.use.baseURL });
  try {
    const status = await auth.request.get('/api/auth/status');
    expect(status.status()).toBe(200);
    if ((await status.json()).setupRequired) {
      const claimToken = process.env.SMOKE_CLAIM_TOKEN;
      if (!claimToken) throw new Error('Pass the first-run claim token from this disposable stack.');
      const setup = await auth.request.post('/api/auth/setup', {
        data: { claimToken, email, password, displayName: 'Smoke Admin', shareCommunityData: false },
      });
      expect(setup.status()).toBe(201);
    }
    await auth.clearCookies();
    const login = await auth.request.post('/api/auth/login', { data: { email, password } });
    expect(login.status()).toBe(200);
    loginCookies = await auth.cookies();
    const catalog = await auth.request.get('/api/catalog');
    expect(catalog.status()).toBe(200);
    expect((await catalog.json()).items).toEqual(expect.arrayContaining([
      expect.objectContaining({ name: appName, version: '4.2.1' }),
    ]));
  } finally {
    await auth.close();
  }
});

test.beforeEach(async ({ page }) => {
  await page.context().addCookies(loginCookies);
  errors = [];
  pending = new Set();
  const record = message => errors.push(`${new URL(page.url()).pathname}: ${message}`);
  page.on('console', message => {
    if (message.type() === 'error') record(message.text());
  });
  page.on('pageerror', error => record(error.message));
  page.on('request', request => {
    if (['fetch', 'xhr'].includes(request.resourceType())) pending.add(request);
  });
  page.on('requestfinished', request => pending.delete(request));
  page.on('requestfailed', request => pending.delete(request));
  await page.goto('/');
});

test.afterEach(async () => {
  await expect.poll(() => pending.size, { message: 'Waiting for page data' }).toBe(0);
  expect(errors, 'Browser console errors and uncaught exceptions').toEqual([]);
});

for (const { label, path, heading } of sections) {
  test(`${label} opens from the sidebar`, async ({ page }) => {
    const sidebar = page.locator('aside nav');
    const main = page.getByRole('main');
    if (label === 'Overview') {
      // A new top-level destination needs its own heading check.
      await expect(sidebar.locator('.app-nav-group > a')).toHaveCount(sections.length);
    }
    // Overview may announce a changing attention count alongside its label.
    const link = sidebar.getByRole('link', label === 'Overview' ? { name: /^Overview\b/ } : { name: label, exact: true });
    await expect(link).toHaveAttribute('href', path);
    if (label === 'Patch Plans') {
      const plans = page.waitForResponse(response => new URL(response.url()).pathname === '/api/application-patch-plans');
      await link.click();
      expect((await plans).status()).toBe(200);
    } else {
      await link.click();
    }
    await expect(page).toHaveURL(url => url.pathname === path);
    await expect(main.getByRole('heading', { level: 1, name: heading, exact: true })).toBeVisible();
    if (label === 'Overview') {
      await expect(main.getByRole('heading', { name: 'Since you last looked', exact: true })).toBeVisible();
    } else if (label === 'Devices') {
      // The initial list is debounced. An empty network queue can precede the first request.
      await expect(main.getByRole('link', { name: 'smoke-mac', exact: true })).toBeVisible();
    } else if (label === 'Settings') {
      await expect(main.getByRole('cell', { name: /^Browser smoke fixture\b/ })).toBeVisible();
    } else if (label === 'Posture') {
      await expect(main.getByRole('heading', { name: 'By rule', exact: true })).toBeVisible();
    }
  });
}

test('rapid Devices search and Site typing reach the URL and the same applied filter', async ({ page }) => {
  await page.locator('aside nav').getByRole('link', { name: 'Devices', exact: true }).click();
  const main = page.getByRole('main');
  const search = main.locator('[data-page-search]');
  const site = main.getByPlaceholder('Site', { exact: true });
  await expect(main.getByRole('link', { name: 'smoke-mac', exact: true })).toBeVisible();
  await main.getByText('More filters', { exact: true }).click();

  // Send individual keys with no delay. A single fill never races the router's previous render.
  const filters = { q: 'smoke-macbook-search', site: 'north-campus-storage' };
  await search.pressSequentially(filters.q);
  await expect(search).toHaveValue(filters.q);
  const applied = page.waitForRequest(request => {
    const url = new URL(request.url());
    return url.pathname === '/api/devices' && url.searchParams.get('site') === filters.site;
  });
  await site.pressSequentially(filters.site);
  await expect(site).toHaveValue(filters.site);
  await expect(search).toHaveValue(filters.q);
  expect(Object.fromEntries(new URL(page.url()).searchParams)).toMatchObject(filters);
  expect(Object.fromEntries(new URL((await applied).url()).searchParams)).toMatchObject({ ...filters, page: '1' });
});

test('Devices → Applications → Catalog shows the installed build in both lists', async ({ page }) => {
  const sidebar = page.locator('aside nav');
  const main = page.getByRole('main');
  await sidebar.getByRole('link', { name: 'Devices', exact: true }).click();
  await expect(main.getByRole('link', { name: 'smoke-mac', exact: true })).toBeVisible();
  await sidebar.getByRole('link', { name: 'Applications', exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === '/devices/applications');
  await expect(main.getByRole('heading', { level: 1, name: 'Applications', exact: true })).toBeVisible();
  await expect(main.getByRole('link', { name: appName, exact: true })).toBeVisible();
  await main.getByRole('link', { name: 'Catalog', exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname === '/devices/applications/catalog');
  await expect(main.getByRole('cell', { name: appName, exact: true })).toBeVisible();
});

test('Right-clicking the Mac OS version shows verified facts with AI off', async ({ page }) => {
  await page.locator('aside nav').getByRole('link', { name: 'Devices', exact: true }).click();
  const main = page.getByRole('main');
  await main.getByRole('link', { name: 'smoke-mac', exact: true }).click();
  const version = main.getByText('OS version', { exact: true }).locator('xpath=following-sibling::dd').getByText('15.4.1', { exact: true });
  await version.hover();
  await version.click({ button: 'right' });
  await page.getByRole('menuitem', { name: 'What is this?' }).click();
  const panel = page.getByRole('dialog');
  await expect(panel.getByRole('heading', { name: 'Verified facts' })).toBeVisible();
  const current = panel.locator('dl > div').filter({ has: page.getByText('Current value', { exact: true }) });
  await expect(current.locator('dd')).toHaveText('15.4.1');
  await expect(panel.getByText(/AI features are off\./)).toBeVisible();
  await expect(panel.getByRole('note')).toHaveCount(0);
  await expect(panel.getByRole('heading', { name: /Model summary|A guess/ })).toHaveCount(0);
});


test('Explain survives scroll anchoring when device history arrives after right-click', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 520 });
  const historyPoint = /\/api\/devices\/[^/]+\/history\/point\?/;
  const historyRequested = page.waitForRequest(historyPoint);
  const held = Promise.withResolvers();
  await page.route(historyPoint, async route => {
    const response = await route.fetch();
    await held.promise;
    await route.fulfill({ response });
  }, { times: 1 });

  const main = page.getByRole('main');
  const version = main.getByText('OS version', { exact: true }).locator('xpath=following-sibling::dd').getByText('15.4.1', { exact: true });
  const item = page.getByRole('menuitem', { name: 'What is this?' });
  const position = () => version.evaluate(el => ({ scroll: window.scrollY, contentTop: window.scrollY + el.getBoundingClientRect().top }));
  let before;
  try {
    await page.locator('aside nav').getByRole('link', { name: 'Devices', exact: true }).click();
    await main.getByRole('link', { name: 'smoke-mac', exact: true }).click();
    await historyRequested;
    // Chromium can choose a sidebar item instead. Give it the selected value as its eligible anchor.
    await version.evaluate(el => el.setAttribute('data-smoke-anchor', ''));
    await page.addStyleTag({ content: 'body *:not([data-smoke-anchor]):not(:has([data-smoke-anchor])) { overflow-anchor: none }' });
    await version.evaluate(el => el.scrollIntoView({ block: 'center', behavior: 'instant' }));
    await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))));
    const box = await version.boundingBox();
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2, { button: 'right' });
    await expect(item).toBeFocused();
    before = await position();
    await page.evaluate(() => {
      window.historyRenderScrolls = [];
      window.addEventListener('scroll', () => window.historyRenderScrolls.push(window.scrollY), true);
    });
  } finally {
    held.resolve();
  }

  await expect(main.getByRole('button', { name: /Operating system: 15.4.1/ })).toBeAttached();
  await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))));
  const after = await position();
  expect(after.contentTop).toBeGreaterThan(before.contentTop);
  expect(after.scroll).toBe(before.scroll);
  const scrolls = await page.evaluate(() => window.historyRenderScrolls);
  for (const offset of scrolls) expect(offset).toBe(before.scroll);
  await expect(item).toBeFocused();
  await item.click();
  await expect(page.getByRole('dialog').getByRole('heading', { name: 'Verified facts' })).toBeVisible();
});

test('A scroll already committed when Explain opens leaves its menu selectable', async ({ page }) => {
  await page.locator('aside nav').getByRole('link', { name: 'Devices', exact: true }).click();
  const main = page.getByRole('main');
  await main.getByRole('link', { name: 'smoke-mac', exact: true }).click();
  await main.getByRole('button', { name: /Operating system: 15.4.1/ }).waitFor();
  const version = main.getByText('OS version', { exact: true }).locator('xpath=following-sibling::dd').getByText('15.4.1', { exact: true });
  await version.hover();
  await version.evaluate(el => {
    window.pendingOpenScroll = new Promise(resolve => {
      el.addEventListener('contextmenu', () => {
        const before = window.scrollY;
        window.scrollBy({ top: 1, behavior: 'instant' });
        const atOpen = window.scrollY;
        window.addEventListener('scroll', () => resolve({
          before, atOpen, atDelivery: window.scrollY,
          menuFocused: document.activeElement?.getAttribute('role') === 'menuitem',
        }), { capture: true, once: true });
      }, { capture: true, once: true });
    });
  });
  await version.click({ button: 'right' });
  const captured = await page.evaluate(() => window.pendingOpenScroll);
  expect(captured.menuFocused).toBe(true);
  expect(captured.atOpen).toBe(captured.before + 1);
  expect(captured.atDelivery).toBe(captured.atOpen);
  await page.getByRole('menuitem', { name: 'What is this?' }).click({ timeout: 3000 });
  await expect(page.getByRole('dialog').getByRole('heading', { name: 'Verified facts' })).toBeVisible();
});
