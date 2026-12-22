import assert from 'node:assert/strict';
import test from 'node:test';
import { createWatchHistory } from '../src/static/history.js';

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
