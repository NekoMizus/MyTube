const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const [root, ui, backend, archive] = process.argv.slice(2);

async function checkWidths(page) {
  for (const width of [320, 1280]) {
    await page.setViewportSize({width, height:830});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  }
}

async function save(page, button, endpoint, expected = 204) {
  const [response] = await Promise.all([
    page.waitForResponse(root + '/api/v1' + endpoint),
    page.waitForEvent('load'),
    page.click(button)
  ]);
  assert.equal(response.status(), expected);
}

async function checkMember(browser, invite) {
  const member = await browser.newPage();
  member.setDefaultTimeout(7000);
  await member.route('https://**', route => route.abort());
  await member.goto(root + '/signup?next=/settings/search');
  await member.fill('[name=invite]', invite);
  await member.fill('[name=username]', 'guest');
  await member.fill('[name=password]', 'test password 123');
  await member.fill('[name=confirm]', 'test password 123');
  await save(member, '.auth .primary', '/auth/signup', 201);
  assert.equal(member.url(), root + '/settings/search');
  await member.check('[name=layout][value=tabbed]');
  await save(member, '#search-layout .primary', '/me/search');
  assert.ok(await member.isChecked('[name=layout][value=tabbed]'));
  await member.goto(root + '/settings/appearance');
  await member.fill('#css', 'body { color: red }');
  await save(member, '#appearance .primary', '/me/appearance');
  assert.equal(await member.inputValue('#css'), 'body { color: red }');
  await member.goto(root + '/settings');
  await member.fill('[name=current]', 'test password 123');
  await member.fill('[name=password]', 'changed password 123');
  await member.fill('[name=confirm]', 'changed password 123');
  await save(member, '#change-password .primary', '/me/password');
  await member.waitForSelector('text=Password changed.');
  assert.equal(member.url(), root + '/login');
  await member.fill('[name=username]', 'guest');
  await member.fill('[name=password]', 'changed password 123');
  await save(member, '.auth .primary', '/auth/login', 200);
  await member.goto(root + '/settings/delete');
  await member.fill('[name=current]', 'changed password 123');
  await member.check('[name=confirm]');
  await save(member, '#delete-account button[type=submit]', '/me', 200);
  await member.waitForSelector('text=Deletion scheduled.');
  await member.fill('[name=username]', 'guest');
  await member.fill('[name=password]', 'changed password 123');
  await save(member, '.auth .primary', '/auth/login', 200);
  await member.waitForSelector('text=Account deletion canceled.');
  await save(member, '[data-logout] button', '/auth/logout');
  assert.equal(member.url(), root + '/login');
  await member.close();
}

async function checkDeviceLogin(browser, settings) {
  const device = await browser.newPage();
  device.setDefaultTimeout(7000);
  await device.route('https://**', route => route.abort());
  await device.goto(ui);
  for (const remote of [false, true]) {
    await device.fill('#server', backend);
    await device.selectOption('#method', 'session');
    await device.fill('#username', 'owner');
    await device.fill('#password', 'test password 123');
    await checkWidths(device);
    const login = device.waitForResponse(backend + '/api/v1/auth/login');
    await device.click('#connect button');
    assert.equal((await login).status(), 200);
    await device.getByText('My local demo').click();
    await device.waitForFunction(() => document.querySelector('video').currentTime > 0);
    assert.equal(await device.inputValue('#password'), '');
    assert.equal(await device.evaluate(() => localStorage.length + sessionStorage.length), 0);
    assert.equal((await device.context().cookies()).length, 0);
    const url = await device.evaluate(() => document.querySelector('video').src);
    if (remote) {
      await settings.goto(root + '/settings');
      await settings.waitForSelector('text=Example web client');
      const devices = await settings.locator('form[data-device]').count();
      const row = '.row:has-text("Example web client") form[data-device]';
      const id = await settings.getAttribute(row, 'data-device');
      await save(settings, row + ' button', '/me/sessions/' + id);
      await settings.waitForSelector('text=Device signed out.');
      assert.equal(await settings.locator(row).count(), 0);
      assert.equal(await settings.locator('form[data-device]').count(), devices - 1);
    }
    const ended = device.waitForResponse(backend + '/api/v1/auth/logout');
    await device.click('#disconnect');
    assert.equal((await ended).status(), remote ? 401 : 204);
    await device.waitForSelector('#connect:visible');
    assert.equal((await device.request.get(url)).status(), 401);
  }
  await device.close();
}

async function run() {
  const browser = await chromium.launch();
  const errors = [];
  try {
    const settings = await browser.newPage();
    await settings.route('https://**', route => route.abort());
    settings.on('pageerror', error => errors.push(error.message));
    settings.setDefaultTimeout(7000);
    await settings.goto(root + '/login');
    await settings.fill('input[name=username]', 'owner');
    await settings.fill('input[name=password]', 'test password 123');
    await save(settings, '.auth .primary', '/auth/login', 200);
    await settings.goto(root + '/settings');
    const exported = settings.waitForResponse(response => response.url() === root + '/api/v1/me/export');
    const file = settings.waitForEvent('download');
    await settings.click('#account-export button');
    assert.equal((await exported).status(), 200);
    assert.equal((await file).suggestedFilename(), 'mytube-account.json');
    const short = settings.waitForResponse(root + '/api/v1/watch/11111111111?mode=short');
    await settings.goto(root + '/shorts/11111111111');
    assert.equal((await short).status(), 200);
    await settings.waitForFunction(() => document.querySelector('#short-video').readyState >= 2);
    await settings.goto(root + '/playlist?new=1&video=11111111111');
    await settings.fill('.list-form [name=title]', 'First list');
    const created = settings.waitForResponse(root + '/api/v1/playlists');
    await settings.click('.list-form button');
    assert.equal((await created).status(), 201);
    await settings.waitForSelector('#playlist .list-items [data-entry]');
    await settings.fill('.add-entry input[name=video_id]', '11111111111');
    await settings.click('.add-entry button');
    await settings.waitForSelector('.list-items li:nth-child(2)');
    await settings.selectOption('#order-mode', 'oldest');
    const ordered = settings.waitForResponse(response => response.url().endsWith('/order'));
    await settings.click('#save-order');
    assert.equal((await ordered).status(), 204);
    await settings.waitForLoadState('load');
    await settings.goto(root + '/?q=demo&source=youtube');
    await settings.waitForSelector('#results-youtube .title');
    assert.equal(await settings.textContent('#results-youtube .title'), 'Remote demo');
    const queued = settings.waitForResponse(root + '/api/v1/downloads');
    await settings.goto(root + '/watch?v=33333333333');
    assert.equal((await queued).status(), 202);
    await settings.waitForFunction(() => document.querySelector('#video').readyState >= 2 &&
      !document.querySelector('#download'));
    await settings.click('#clip');
    await settings.fill('#clip-editor [name=name]', 'Intro');
    const clip = settings.waitForResponse(root + '/api/v1/clips');
    await settings.click('#clip-editor .white');
    assert.equal((await clip).status(), 201);
    await settings.goto(root + '/clips');
    await settings.waitForSelector('#clips article');
    settings.once('dialog', dialog => dialog.accept());
    await settings.click('#clips [aria-label="Delete clip"]');
    await settings.waitForSelector('text=Choose Clip under a video');
    const alerts = settings.waitForResponse(root + '/api/v1/notifications/read');
    await settings.click('#notifications');
    assert.equal((await alerts).status(), 200);
    await settings.goto(root + '/settings/algorithm?scope=category:1');
    await settings.selectOption('[name=enabled_completion]', 'allow');
    await save(settings, '.save-rules button', '/admin/recommendations?scope=category%3A1');
    await settings.goto(root + '/settings/recommendations');
    await settings.fill('[name=page_size]', '42');
    await settings.selectOption('[name=block_shorts_mode]', 'latest');
    await save(settings, '.save-rules button', '/me/recommendations');
    assert.equal(await settings.inputValue('[name=block_shorts_mode]'), 'latest');
    assert.equal(await settings.inputValue('[name=page_size]'), '42');
    await settings.goto(root + '/settings/signups');
    await settings.check('[name=signup][value=invite]');
    await save(settings, '#signup-policy button', '/admin/signups');
    await settings.click('#create-invite button');
    await settings.waitForSelector('#invite-code:visible');
    assert.ok((await settings.inputValue('#invite-code')).length >= 20);
    await save(settings, '[data-invite] button', '/admin/invites/1');
    assert.equal(await settings.locator('[data-invite]').count(), 0);
    await settings.goto(root + '/settings/categories/new');
    await settings.fill('input[name=name]', 'Mobile');
    await settings.check('input[name=watch]');
    await save(settings, 'form[data-category] .primary', '/admin/categories', 201);
    await settings.waitForSelector('text=Category saved.');
    await settings.click('[aria-label="Edit Mobile"]');
    await settings.check('input[name=download]');
    await save(settings, 'form[data-category] .primary', '/admin/categories/2');
    await settings.goto(root + '/settings/users/new');
    await settings.fill('input[name=username]', 'viewer');
    await settings.fill('input[name=password]', 'test password 123');
    await settings.fill('input[name=confirm]', 'test password 123');
    await settings.selectOption('select[name=category]', {label:'Mobile'});
    await save(settings, 'form[data-member] .primary', '/admin/users', 201);
    await settings.click('[aria-label="Edit viewer"]');
    await settings.selectOption('[name=download]', 'deny');
    await save(settings, 'form[data-member] .primary', '/admin/users/2');
    await settings.waitForSelector('text=Custom permissions');
    await settings.goto(root + '/settings/signups');
    await settings.click('#create-invite button');
    await settings.waitForSelector('#invite-code:visible');
    await checkMember(browser, await settings.inputValue('#invite-code'));
    await settings.goto(root + '/settings/limits');
    const limit = '.limit-form:has(input[name=user_id])';
    await settings.fill(limit + ' input[name=weekly]', '23');
    await save(settings, limit + ' .primary', '/admin/limits');
    assert.equal(await settings.inputValue(limit + ' input[name=weekly]'), '23');
    await settings.goto(root + '/settings/storage');
    await settings.fill('[name=label]', 'Test archive');
    await settings.fill('[name=path]', archive);
    await save(settings, '[data-storage] .primary', '/admin/storage', 201);
    const location = 'form[data-storage]:has(input[value=stage])';
    for (const id of ['1', '0']) {
      await settings.selectOption(location + ' select', id);
      await save(settings, location + ' button', '/admin/storage/rules');
      assert.equal(await settings.inputValue(location + ' select'), id);
    }
    await save(settings, '[data-storage] .danger', '/admin/storage/1');
    await settings.goto(root + '/settings/downloader?config=watch');
    await settings.fill('input[name=socket_timeout]', '48');
    await save(settings, '#downloader .primary', '/admin/downloader/watch');
    assert.equal(await settings.inputValue('input[name=socket_timeout]'), '48');
    await settings.goto(root + '/settings/sources');
    await settings.selectOption('select[name=provider]', 'youtube-js');
    await save(settings, '#source-policy .primary', '/admin/sources');
    assert.equal(await settings.inputValue('select[name=provider]'), 'youtube-js');
    await settings.fill('#import-metadata input[name=limit]', '0');
    await settings.click('#import-metadata .primary');
    await settings.waitForSelector('text=Confirm the full dataset import');
    await settings.fill('#import-metadata input[name=limit]', '1');
    await save(settings, '#import-metadata .primary', '/admin/youniverse', 202);
    await settings.waitForSelector('text=YouNiverse channels import queued');
    await settings.goto(root + '/settings/api');
    await settings.fill('[name=origins]', ui);
    await save(settings, '#save-origins .primary', '/admin/origins');
    await checkDeviceLogin(browser, settings);
    await settings.goto(root + '/settings/api');
    await settings.fill('[name=name]', 'Library viewer');
    for (const scope of ['downloads:write', 'search:remote', 'playlists:write']) {
      await settings.check('[value="' + scope + '"]');
    }
    const app = settings.waitForResponse(root + '/api/v1/me/tokens');
    await settings.getByText('Create token').click();
    assert.equal((await app).status(), 201);
    await settings.waitForSelector('#app-token:visible');
    const token = await settings.inputValue('#app-token');
    await checkWidths(settings);

    await settings.goto(root + '/api/docs');
    await settings.waitForSelector('#filter:enabled');
    assert.equal(await settings.textContent('#endpoint option:checked'), 'GET /info');
    await settings.fill('#filter', 'no such operation');
    assert.ok(await settings.isDisabled('form button'));
    await settings.fill('#filter', 'admin logs');
    assert.equal(await settings.textContent('#endpoint option:checked'), 'GET /admin/logs');
    await settings.selectOption('[name=kind]', ['library', 'system']);
    await settings.fill('#filter', '');
    await settings.fill('#token', token);
    await settings.selectOption('#endpoint', {label:'GET /videos'});
    await settings.click('form button');
    await settings.waitForFunction(() => document.querySelector('pre').textContent.includes('My local demo'));
    await checkWidths(settings);
    await settings.selectOption('#endpoint', {label:'POST /playlists'});
    await settings.click('form button');
    await settings.waitForFunction(() => document.querySelector('output').textContent.startsWith('201'));

    // A fresh context has no website cookies. Both origins must work independently.
    const page = await browser.newPage();
    page.setDefaultTimeout(7000);
    page.on('pageerror', error => errors.push(error.message));
    await page.route('https://**', route => route.abort());
    await page.goto(ui);
    await page.fill('#server', backend);
    await page.fill('#token', token);
    await page.click('#connect button');
    await page.getByText('My local demo').click();
    await page.waitForFunction(() => document.querySelector('video').currentTime > 0.1);
    await page.evaluate(() => {
      document.querySelector('video').currentTime = 3;
      document.querySelector('track').track.mode = 'showing';
    });
    await page.waitForFunction(() => document.querySelector('video').currentTime > 3.1 &&
      document.querySelector('track').readyState === 2);
    await checkWidths(page);
    await page.fill('#query', 'local');
    await page.click('#search button');
    await page.waitForSelector('#videos button');
    await page.selectOption('#provider', 'youtube');
    await page.click('#search button');
    await page.getByText('Remote demo').click();
    await page.waitForFunction(() => document.querySelector('#player h1').textContent === 'Remote demo' &&
      document.querySelector('video').currentTime > 0);
    const resolved = page.waitForResponse(backend + '/api/v1/library/resolve');
    await page.click('#recent');
    assert.equal((await resolved).status(), 200);
    await page.waitForSelector('text=Recently played in this tab');
    assert.equal(await page.locator('#videos button').count(), 2);
    assert.equal(await page.textContent('#videos button:last-child strong'), 'My local demo');
    await checkWidths(page);
    const url = await page.evaluate(() => document.querySelector('video').src);
    await settings.goto(root + '/settings/api');
    await save(settings, '[data-token] button', '/me/tokens/1');
    await settings.waitForSelector('text=App access revoked');
    assert.equal((await page.request.get(url)).status(), 401);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
