import assert from 'node:assert/strict';
import test from 'node:test';
import { createSearchHistory, createWatchHistory } from '../website/static/history.js';
import { accountPrefix, removeReplays } from '../website/static/storage.js';

function account(values = {}) {
  return {
    get: (key, fallback) => values[key] ?? fallback,
    set: (key, value) => { values[key] = value; }
  };
}

test('Existing watch history keeps the most recent play first without duplicates', () => {
  const history = createWatchHistory(account({history:['one','two']}));
  assert.equal(history.paused, false);
  history.record('two');
  history.record('two');
  history.record('three');
  assert.deepEqual(history.recent, ['three','two','one']);
  history.remove('two');
  assert.deepEqual(history.recent, ['three','one']);
});

test('Pausing applies to open players and preserves the list until recording resumes', () => {
  const storage = account({history:['one','two']});
  const player = createWatchHistory(storage);
  const page = createWatchHistory(storage);
  page.paused = true;
  player.record('three');
  player.record('two');
  assert.deepEqual(page.recent, ['one','two']);
  const reopened = createWatchHistory(storage);
  assert.equal(reopened.paused, true);
  reopened.paused = false;
  player.record('four');
  assert.deepEqual(page.recent, ['four','one','two']);
});

test('Clearing removes all history and preserves pause, other preferences and other accounts', () => {
  const values = {history:['one','unavailable'], 'position:one':13, saved:['one'], 'rating:one':1};
  const history = createWatchHistory(account(values));
  const other = createWatchHistory(account());
  history.paused = true;
  history.clear();
  history.record('two');
  other.record('two');
  assert.deepEqual(values, {history:[], historyPaused:true, 'position:one':13, saved:['one'], 'rating:one':1});
  assert.deepEqual(other.recent, ['two']);
  history.paused = false;
  history.record('three');
  assert.deepEqual(history.recent, ['three']);
});

test('Removing or clearing watch history also erases the matching local replay counts', () => {
  const local = {
    'mytube:replays:one':'[1]', 'mytube:replays:alias':'[1]', 'mytube:replays:nv:sm9':'[2]',
    'mytube:user:2:replays:one':'[3]', 'mytube:position:one':'13',
    removeItem(key) { delete this[key]; }
  };
  const redirects = new Map([['alias','one']]);
  const history = createWatchHistory(account({history:['one','nv:sm9']}),
    id => removeReplays(local, accountPrefix('1'), redirects, id));
  history.remove('one');
  assert.equal(local['mytube:replays:one'], undefined);
  assert.equal(local['mytube:replays:alias'], undefined);
  assert.equal(local['mytube:replays:nv:sm9'], '[2]');
  history.clear();
  assert.equal(local['mytube:replays:nv:sm9'], undefined);
  assert.equal(local['mytube:user:2:replays:one'], '[3]');
  assert.equal(local['mytube:position:one'], '13');
});

test('Search history trims queries, keeps exact repeats once and ignores invalid input', () => {
  const history = createSearchHistory(account());
  history.record('  café & tea  ');
  history.record('猫');
  history.record('café & tea');
  history.record('   ');
  history.record('a\0b');
  history.record('x'.repeat(201));
  assert.deepEqual(history.recent, ['café & tea', '猫']);
  history.remove('café & tea');
  assert.deepEqual(history.recent, ['猫']);
});

test('Search pause and clear work across tabs independently of watch history and other accounts', () => {
  const storage = account();
  const header = createSearchHistory(storage);
  const settings = createSearchHistory(storage);
  const other = createSearchHistory(account());
  const watch = createWatchHistory(storage);
  header.record('one');
  header.record('two');
  settings.paused = true;
  header.record('one');
  header.record('three');
  watch.record('video');
  other.record('three');
  assert.deepEqual(settings.recent, ['two', 'one']);
  settings.remove('two');
  assert.deepEqual(header.recent, ['one']);
  settings.clear();
  assert.equal(createSearchHistory(storage).paused, true);
  assert.deepEqual(header.recent, []);
  assert.deepEqual(other.recent, ['three']);
  assert.deepEqual(watch.recent, ['video']);
  watch.paused = true;
  settings.paused = false;
  header.record('four');
  assert.deepEqual(settings.recent, ['four']);
});

test('Only the last 100 distinct searches are kept and malformed saved items are skipped', () => {
  const history = createSearchHistory(account({searchHistory:[null, {}, 'ok', '']}));
  assert.deepEqual(history.recent, ['ok']);
  for (let i = 1; i <= 101; i++) history.record(String(i));
  assert.equal(history.recent.length, 100);
  assert.equal(history.recent.at(-1), '2');
});
