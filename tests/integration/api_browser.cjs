const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const [root, ui, backend, archive] = process.argv.slice(2);

async function checkWidths(page) {
  for (const width of [320, 1280]) {
    await page.setViewportSize({width, height:830});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  }
}

async function setStorage(page, from, to) {
  const select = page.getByLabel('Storage label');
  await select.waitFor();
  assert.equal(await select.inputValue(), from);
  assert.ok(await page.isDisabled('.storage-form button'));
  await checkWidths(page);
  await select.selectOption(to);
  await page.keyboard.press('Tab');
  await page.keyboard.press('Enter');
  await page.waitForSelector('#toast:text("Storage set to")');
  assert.match(await page.textContent('#toast'), /for 1 video$/);
}

async function checkChannelPlaylists(page) {
  const channel = root + '/?channel=UC' + 'b'.repeat(22);
  await page.goto(channel);
  await page.focus('[data-section=playlists]');
  await page.keyboard.press('Enter');
  await page.waitForSelector('.directory-message:text("Select Get playlists")');
  assert.ok(await page.isHidden('.selection-controls'));
  const accepted = page.waitForResponse(root + '/api/v1/downloads');
  await page.click('#get-playlists');
  assert.equal((await accepted).status(), 202);
  const queue = await page.context().newPage();
  await queue.goto(root + '/settings/queue');
  await queue.waitForSelector('.job-progress:has-text("40%")');
  assert.equal(await queue.getAttribute('#queue progress', 'value'), '40');
  assert.equal(await queue.textContent('#queue [data-state=running] .job-title'), 'Studio');
  await checkWidths(queue);
  await queue.waitForSelector('#queue [data-state=done]:has-text("Channel playlists")', {timeout:8000});
  await queue.close();
  await page.waitForSelector('.playlist-grid .list-card');
  await checkWidths(page);
  assert.equal(await page.textContent('.list-count'), '1 video');
  await page.click('.list-card');
  await page.waitForSelector('#playlist .list-items [data-entry]');
  await page.goto(channel + '&tab=playlists');
  await page.waitForSelector('.list-card:has-text("View full playlist")');
  await page.click('[data-section=videos]');
  await page.waitForSelector('#grid .video-card');
}

async function checkSelection(page, playlistUrl) {
  const button = name => page.getByRole('button', {name, exact:true});
  await page.goto(root + '/?channel=UC' + 'b'.repeat(22));
  await button('Download all').click();
  assert.match(await page.textContent('.selection-dialog'), /50 videos/);
  await button('Cancel').click();
  await button('Select videos').click();
  await checkWidths(page);
  assert.ok(await button('Download selected').isDisabled());
  await page.check('.selection-bar input');
  assert.equal(await page.textContent('.selection-bar strong'), '49 selected');
  await button('Clear selection').click();
  await page.locator('.video-choice input').first().focus();
  await page.keyboard.press('Space');
  await page.click('#channel-videos button:text("Oldest")');
  await page.click('[data-section=shorts]');
  await page.click('.video-choice');
  assert.equal(await page.textContent('.selection-bar strong'), '2 selected');
  await button('Add to playlist').click();
  const saved = page.waitForResponse(response => response.url().endsWith('/items'));
  await page.click('#dialog-body button:text("First list")');
  assert.equal((await saved).status(), 201);
  await page.goto(playlistUrl);
  await button('Select videos').click();
  await checkWidths(page);
  await page.check('.selection-bar input');
  assert.equal(await page.locator('.video-choice input:checked').count(), 4);
  await button('Clear selection').click();
  await page.locator('.video-choice').first().click();
  assert.equal(await page.locator('.video-choice input:checked').count(), 1);
  assert.ok(await button('Download selected').isDisabled());
  await button('Set storage').click();
  await setStorage(page, '0', '1');
  await button('Set storage').click();
  await setStorage(page, '1', '0');
  await button('Clear selection').click();
  await page.getByLabel('Select Episode 50', {exact:true}).check();
  await button('Add to playlist').click();
  await button('New playlist').click();
  await page.fill('.selection-create input', 'Just Shorts');
  const created = page.waitForResponse(root + '/api/v1/playlists');
  await button('Create playlist').click();
  assert.equal((await created).status(), 201);
  await button('Download selected').click();
  const job = page.waitForResponse(root + '/api/v1/downloads/batch');
  await button('Download').click();
  assert.deepEqual((await job).request().postDataJSON(), {video_ids:['00000000050']});
  await button('Done').click();
  await button('Cancel selection').click();
  await button('Download all').click();
  const all = page.waitForResponse(root + '/api/v1/downloads/batch');
  await button('Download').click();
  assert.deepEqual((await all).request().postDataJSON().video_ids.sort(), ['00000000001', '00000000050']);
  await button('Done').click();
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

async function checkSync(browser, first, errors) {
  const second = await browser.newPage();
  const sync = root + '/api/v1/me/sync';
  const requests = [];
  second.setDefaultTimeout(7000);
  second.on('pageerror', error => errors.push(error.message));
  second.on('request', request => {
    if (request.url().startsWith(sync)) requests.push(request.url());
  });
  await second.route('https://**', route => route.abort());
  const synced = page => page.waitForFunction(() =>
    !Object.keys(localStorage).some(key => key.startsWith('mytube:sync-pending:')));
  const play = (page, time) => page.evaluate(async time => {
    const video = document.querySelector('#video');
    await video.play();
    video.currentTime = time;
    const paused = new Promise(resolve => video.addEventListener('pause', () => resolve(), {once:true}));
    video.pause();
    await paused;
  }, time);
  const settings = root + '/settings';
  const watch = root + '/watch?v=11111111111';
  await first.goto(settings);
  await first.waitForSelector('#sync-connect:visible');
  assert.equal(await first.isChecked('#sync-copy'), false);
  await first.evaluate(() => {
    localStorage.setItem('mytube:searchHistory', '["from the first browser"]');
    localStorage.setItem('mytube:history', JSON.stringify(Array.from({length:110}, (_, i) => String(i).padStart(11, '0'))));
    localStorage.setItem('mytube:saved', '["88888888888"]');
    localStorage.setItem('mytube:saved-cards', JSON.stringify([
      {id:'88888888888', title:'Saved remote preview', channel:'Test', url:'temporary ticket'}
    ]));
  });
  await checkWidths(first);
  await first.check('#sync-copy');
  await save(first, '#sync-connect', '/me/sync', 200);
  await first.waitForSelector('#sync-disconnect:visible');
  await first.goto(watch);
  await first.waitForSelector('#like[aria-pressed=false]');
  await play(first, 1.5);
  await first.click('#more');
  await first.getByText('Save to Watch later', {exact:true}).click();
  await first.click('#like');
  await first.click('#subscribe');
  await first.fill('#composer textarea', 'My private comment');
  await first.click('#composer .blue');
  await first.waitForSelector('#threads article');
  await synced(first);
  assert.equal(await first.evaluate(() => JSON.parse(localStorage.getItem('mytube:history')).length), 110);

  // Signing in alone must leave this browser's activity private and separate.
  await second.goto(root + '/login');
  await second.fill('[name=username]', 'owner');
  await second.fill('[name=password]', 'test password 123');
  await save(second, '.auth .primary', '/auth/login', 200);
  await second.evaluate(() => localStorage.setItem('mytube:searchHistory', '["only here"]'));
  await second.goto(settings);
  await second.waitForSelector('#sync-connect:visible');
  assert.deepEqual(requests, []);
  assert.equal(await second.isChecked('#sync-copy'), false);
  await save(second, '#sync-connect', '/me/sync', 200);
  await second.waitForSelector('#sync-disconnect:visible');
  await checkWidths(second);
  await second.goto(root + '/?feed=history');
  await second.waitForSelector('.title:has-text("My local demo")');
  assert.ok(requests.some(url => url.includes('?after=')));
  await second.goto(root + '/?feed=saved');
  await second.waitForSelector('.title:has-text("Saved remote preview")');
  await second.goto(watch);
  await second.click('#more');
  await second.getByText('Remove from Watch later', {exact:true}).waitFor();
  await second.click('#more');
  for (const id of ['like', 'subscribe']) {
    await second.waitForSelector('#' + id + '[aria-pressed=true]', {state:'attached'});
  }
  await second.waitForSelector('#threads article:has-text("My private comment")');
  await second.waitForFunction(() => document.querySelector('#video').currentTime >= 1.5);
  await play(second, 3);
  await second.click('#dislike');
  await synced(second);
  await first.evaluate(() => window.dispatchEvent(new Event('online')));
  await first.waitForSelector('#dislike[aria-pressed=true]');
  await second.goto(settings + '/search');
  await second.waitForSelector('#recent-searches li');
  assert.deepEqual(await second.locator('#recent-searches .grow').allTextContents(), ['from the first browser']);
  await second.click('#pause-search-history');
  await synced(second);
  await first.goto(settings + '/search');
  await first.waitForSelector('#pause-search-history:has-text("Resume")');
  // Leaving the older paused player must not overwrite newer progress.
  await second.goto(watch);
  await second.waitForFunction(() => document.querySelector('#video').currentTime >= 3);

  // A temporarily unreachable server must not lose edits on navigation.
  await second.route(sync, route => route.request().method() === 'PATCH' ? route.abort() : route.continue());
  await second.fill('#composer textarea', 'Queued comment');
  await second.click('#composer .blue');
  await second.waitForSelector('#toast:has-text("Sync interrupted")');
  await second.reload();
  await second.fill('#composer textarea', 'Keep this draft');
  await second.click('#composer .blue');
  assert.equal(await second.inputValue('#composer textarea'), 'Keep this draft');
  await second.goto(settings);
  await second.waitForSelector('#sync-status:has-text("Couldn’t load")');
  const prompt = second.waitForEvent('dialog').then(async dialog => {
    assert.match(dialog.message(), /discard changes/);
    await dialog.dismiss();
  });
  await Promise.all([prompt, second.click('#sync-disconnect')]);
  await second.unroute(sync);
  await second.evaluate(() => window.dispatchEvent(new Event('online')));
  await synced(second);
  await first.goto(watch);
  await first.waitForSelector('#threads article:has-text("Queued comment")');
  await second.goto(settings);
  await Promise.all([second.waitForEvent('load'), second.click('#sync-disconnect')]);
  await second.goto(settings + '/search');
  await second.waitForSelector('#recent-searches li');
  assert.deepEqual(await second.locator('#recent-searches .grow').allTextContents(), ['only here']);

  await second.goto(settings);
  await save(second, '#sync-connect', '/me/sync', 200);
  await second.waitForSelector('#sync-disconnect:visible');
  await first.goto(settings);
  await first.click('#sync-erase');
  await checkWidths(first);
  await save(first, '#sync-delete', '/me/sync');
  await first.waitForSelector('#sync-connect:visible');
  assert.equal(await first.isVisible('#sync-erase'), false);
  assert.equal(await first.evaluate(() => localStorage.getItem('mytube:sync-generation')), null);
  await second.evaluate(() => window.dispatchEvent(new Event('online')));
  await second.waitForSelector('#sync-connect:visible');
  assert.equal(await second.evaluate(() => localStorage.getItem('mytube:sync-generation')), null);
  await second.close();
}

async function checkSyncPermissions(browser, owner, errors) {
  const member = await browser.newPage();
  member.setDefaultTimeout(7000);
  member.on('pageerror', error => errors.push(error.message));
  await member.route('https://**', route => route.abort());
  const access = async comments => {
    const status = await owner.evaluate(async comments => {
      const {api} = await import('/static/client.js');
      return (await api('/admin/users/2', {method:'PATCH', json:{overrides:{comments}}})).status;
    }, comments);
    assert.equal(status, 204);
  };
  await access('allow');
  await member.goto(root + '/login?next=/settings');
  await member.fill('[name=username]', 'viewer');
  await member.fill('[name=password]', 'test password 123');
  await save(member, '.auth .primary', '/auth/login', 200);
  await save(member, '#sync-connect', '/me/sync', 200);
  await member.goto(root + '/?channel=UC' + 'a'.repeat(22));
  await member.getByRole('button', {name:'Select videos'}).click();
  assert.equal(await member.locator('.selection-controls [aria-label="Download all"]').count(), 0);
  assert.deepEqual(await member.locator('.selection-bar .selection-actions button').allTextContents(), ['Add to playlist']);
  await member.goto(root + '/watch?v=11111111111');
  await member.waitForSelector('#composer textarea');
  const sync = root + '/api/v1/me/sync';
  await member.route(sync, route => route.request().method() === 'PATCH' ? route.abort() : route.continue());
  await member.fill('#composer textarea', 'Wait for comment access');
  await member.click('#composer .blue');
  await member.waitForSelector('#toast:has-text("Sync interrupted")');
  await member.unroute(sync);
  await access('deny');
  await member.reload();
  await member.waitForSelector('#like[aria-pressed=false]');
  assert.equal(await member.locator('#composer').count(), 0);
  const saved = member.waitForResponse(response => response.url() === sync && response.request().method() === 'PATCH');
  await member.click('#like');
  assert.equal((await saved).status(), 200);
  await member.reload();
  await member.waitForSelector('#like[aria-pressed=true]');
  await access('allow');
  await member.reload();
  await member.waitForSelector('#threads article:has-text("Wait for comment access")');
  await member.close();
}

async function run() {
  const browser = await chromium.launch();
  const errors = [];
  try {
    const settings = await (await browser.newContext()).newPage();
    await settings.route('https://**', route => route.abort());
    settings.on('pageerror', error => errors.push(error.message));
    settings.setDefaultTimeout(7000);
    await settings.goto(root + '/login');
    await settings.fill('input[name=username]', 'owner');
    await settings.fill('input[name=password]', 'test password 123');
    await save(settings, '.auth .primary', '/auth/login', 200);
    await settings.goto(root + '/settings/queue');
    await checkWidths(settings);
    settings.once('dialog', dialog => dialog.dismiss());
    await settings.getByRole('button', {name:'Clear queue'}).click();
    assert.equal(await settings.locator('#queue [data-state=queued]').count(), 1);
    settings.once('dialog', dialog => dialog.accept());
    await save(settings, '#clear-queue button', '/admin/queue', 200);
    await settings.getByText('Removed 1 queued job.').waitFor();
    assert.ok(await settings.isDisabled('#clear-queue button'));
    assert.equal(await settings.locator('#queue [data-state=queued]').count(), 0);
    await settings.goto(root + '/settings');
    const exported = settings.waitForResponse(response => response.url() === root + '/api/v1/me/export');
    const file = settings.waitForEvent('download');
    await settings.click('#account-export button');
    assert.equal((await exported).status(), 200);
    assert.equal((await file).suggestedFilename(), 'mytube-account.json');
    // A small Home batch still contains five regular cards. Watch uses its own limit.
    await settings.goto(root + '/settings/recommendations');
    await settings.fill('[name=page_size]', '5');
    await settings.fill('[name=watch_queue_size]', '3');
    await settings.selectOption('[name=infinite_scroll]', '0');
    await save(settings, '.save-rules button', '/me/recommendations');
    await settings.goto(root + '/');
    await settings.waitForSelector('#grid > .video-card');
    assert.equal(await settings.locator('#grid > .video-card').count(), 5);
    assert.equal(await settings.locator('#grid .home-block').count(), 0);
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
    const playlistUrl = settings.url();
    await settings.selectOption('#order-mode', 'oldest');
    const ordered = settings.waitForResponse(response => response.url().endsWith('/order'));
    await settings.click('#save-order');
    assert.equal((await ordered).status(), 204);
    await settings.waitForLoadState('load');
    await settings.goto(root + '/?q=demo&source=youtube');
    await settings.waitForSelector('#results-youtube .title');
    assert.equal(await settings.textContent('#results-youtube .title'), 'Remote demo');
    const queued = settings.waitForResponse(root + '/api/v1/downloads');
    const batches = [];
    const batchUrl = root + '/api/v1/downloads/batch';
    const recordBatch = request => {
      if (request.url() === batchUrl) batches.push(request.postDataJSON());
    };
    settings.on('request', recordBatch);
    await settings.goto(root + '/watch?v=33333333333');
    assert.equal((await queued).status(), 202);
    await settings.waitForFunction(() => document.querySelector('#video').readyState >= 2 &&
      !document.querySelector('#download'));
    const previousSize = settings.viewportSize();
    await settings.setViewportSize({width:1600, height:900});
    await settings.click('#save');
    await settings.waitForSelector('#dialog[open] button:text-is("First list")');
    assert.equal(await settings.getAttribute('#dialog a[href*=new]', 'href'), '/playlist?new=1&video=33333333333');
    await settings.keyboard.press('Escape');
    await settings.setViewportSize(previousSize);
    const recommendations = () => settings.locator('.recommendation a').evaluateAll(links =>
      links.map(link => new URL(link.href).searchParams.get('v')));
    const order = await recommendations();
    assert.equal(order[0], '55555555555');
    assert.deepEqual(order.slice(1).sort(), ['44444444444', '66666666666']);
    assert.equal(await settings.getAttribute('#next', 'title'), 'Website download sequel');
    assert.deepEqual(batches, []);
    const batch = settings.waitForResponse(batchUrl);
    await settings.click('#play');
    assert.equal((await (await batch).json()).queued, 3);
    await settings.click('#play');
    await settings.click('#filters button:text("From Series")');
    await settings.click('#filters button:text("All")');
    assert.deepEqual(await recommendations(), order);
    await settings.evaluate(async () => {
      const video = document.querySelector('#video');
      await video.play();
      video.pause();
    });
    await settings.click('#clip');
    settings.off('request', recordBatch);
    assert.deepEqual(batches, [{mode:'up_next', video_ids:order}]);
    const editor = settings.locator('#clip-editor');
    for (const width of [320, 1280]) {
      await settings.setViewportSize({width, height:830});
      assert.ok(await editor.evaluate(panel =>
        panel.getBoundingClientRect().top >= document.querySelector('#player').getBoundingClientRect().bottom &&
        panel.scrollWidth <= panel.clientWidth));
    }
    for (const [point, time] of [['start', 1.25], ['end', 4]]) {
      const input = editor.getByLabel(point === 'start' ? 'Start' : 'End', {exact:true});
      const before = await input.inputValue();
      await editor.getByRole('button', {name:'Pick ' + point}).press('Enter');
      await settings.locator('#video').evaluate((video, t) => video.currentTime = t, time);
      assert.equal(await input.inputValue(), before);
      await editor.getByRole('button', {name:'Set ' + point}).click();
      assert.equal(await input.inputValue(), point === 'start' ? '0:01.250' : '0:04');
    }
    await editor.getByRole('button', {name:'Preview'}).click();
    await settings.waitForSelector('#stop-loop:visible');
    await editor.getByRole('button', {name:'Pick start'}).click();
    assert.ok(await settings.isHidden('#stop-loop'));
    await editor.getByRole('button', {name:'Pick end'}).click();
    assert.ok(await editor.getByRole('button', {name:'Pick start'}).isVisible());
    await settings.locator('#video').evaluate(video => video.currentTime = 5);
    await editor.getByRole('button', {name:'Set end'}).click();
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
    await settings.selectOption('[name=infinite_scroll]', '1');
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
    await settings.goto(playlistUrl);
    await settings.click('#playlist-storage');
    await setStorage(settings, '0', '1');
    await settings.goto(root + '/watch?v=11111111111');
    await settings.waitForFunction(() => document.querySelector('#video').readyState >= 2);
    await settings.waitForFunction(() => document.querySelector('track').readyState === 2);
    await settings.click('#more');
    await settings.click('#popup :text("Show transcript")');
    await settings.waitForSelector('#panel button:text("Hello!")');
    await settings.keyboard.press('f');
    await settings.waitForSelector('#player:is(:fullscreen, .expanded)');
    assert.equal(await settings.locator('#player #panel').count(), 0);
    await settings.keyboard.press('f');
    await settings.waitForSelector('#player:is(:fullscreen, .expanded)', {state:'detached'});
    for (const width of [1280, 320]) {
      await settings.setViewportSize({width, height:830});
      assert.ok(await settings.locator('#panel').evaluate(panel => {
        const rect = panel.getBoundingClientRect();
        return rect.top >= document.querySelector('#player').getBoundingClientRect().bottom &&
          rect.bottom <= document.querySelector('#details h1').getBoundingClientRect().top &&
          panel.scrollWidth <= panel.clientWidth;
      }));
    }
    await settings.click('#panel .circle');
    await settings.setViewportSize(previousSize);
    await settings.click('#more');
    await settings.click('#popup :text("Set storage")');
    await setStorage(settings, '1', '0');
    await settings.goto(root + '/?channel=UC' + 'a'.repeat(22));
    await settings.click('#channel-storage');
    await settings.waitForSelector('.storage-form select');
    assert.match(await settings.textContent('.storage-form'), /1 video in this channel/);
    await setStorage(settings, '0', '1');
    await settings.goto(root + '/?feed=downloads');
    const demo = settings.getByRole('button', {name:'More options for My local demo'});
    await settings.click('[data-section=unlabeled]');
    assert.equal(await demo.count(), 0);
    await checkWidths(settings);
    await settings.click('[data-section=all]');
    await demo.click();
    await settings.click('#popup :text("Set storage")');
    await setStorage(settings, '1', '0');
    await settings.click('[data-section=unlabeled]');
    await demo.waitFor();
    await checkChannelPlaylists(settings);
    await checkSelection(settings, playlistUrl);
    await settings.goto(root + '/settings/storage');
    await save(settings, '[data-storage] .danger', '/admin/storage/1');
    await settings.goto(root + '/settings/downloader?config=queue');
    await checkWidths(settings);
    assert.equal(await settings.getAttribute('#job_delay', 'placeholder'), '15 (default)');
    await settings.fill('#job_delay', '35');
    await save(settings, '#downloader .primary', '/admin/downloader/queue');
    assert.equal(await settings.inputValue('#job_delay'), '35');
    await settings.click('#downloader [data-defaults]');
    await save(settings, '#downloader .primary', '/admin/downloader/queue');
    assert.equal(await settings.inputValue('#job_delay'), '');
    await settings.goto(root + '/settings/downloader?config=watch');
    await settings.fill('input[name=socket_timeout]', '48');
    await save(settings, '#downloader .primary', '/admin/downloader/watch');
    assert.equal(await settings.inputValue('input[name=socket_timeout]'), '48');
    const cookies = settings.locator('#downloader-cookies');
    await cookies.locator('summary').click();
    await settings.setInputFiles('#cookies', {
      name:'cookies.txt', mimeType:'text/plain',
      buffer:Buffer.from('# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tdemo\n')
    });
    await checkWidths(settings);
    await cookies.getByRole('button', {name:'Add file'}).click();
    await settings.waitForSelector('text=Downloader cookies saved.');
    await cookies.locator('summary').click();
    await checkWidths(settings);
    settings.once('dialog', dialog => dialog.accept());
    await cookies.getByRole('button', {name:'Remove file'}).click();
    await settings.waitForSelector('text=Downloader cookies removed.');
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
    await checkSync(browser, settings, errors);
    await checkSyncPermissions(browser, settings, errors);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
