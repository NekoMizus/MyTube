import assert from 'node:assert/strict';
import test from 'node:test';
import { browserData } from '../website/static/storage.js';

const values = new Map([
  ['mytube:history', '["one"]'],
  ['mytube:rating:one', '1'],
  ['mytube:user:2:searchHistory', '["two"]'],
  ['mytube:user:2:posts:nv:sm9', '[{"text":"猫"}]'],
  ['mytube:user:2:position:nv:sm9', '12.5'],
  ['mytube:user:2:replays:nv:sm9', '[1,2,0]'],
  ['mytube:user:2:historyPaused', 'false'],
  ['mytube:user:2:scrollingComments', 'true'],
  ['mytube:user:2:sponsorBlock', 'false'],
  ['mytube:user:2:subscriptions', 'broken'],
  ['mytube:user:20:history', '["other"]'],
  ['mytube:user:2:unrelated', 'true'],
  ['mytube:unrelated', 'true'],
  ['history', '["other app"]']
]);
const storage = {
  length:values.size,
  key:index => [...values.keys()][index],
  getItem:key => values.get(key)
};

test('The original admin prefix never includes member or unrelated browser data', () => {
  assert.deepEqual(browserData(storage, '1'), {history:['one'], 'rating:one':1});
});

test('Member export includes this account’s local activity, player state and settings', () => {
  assert.deepEqual(browserData(storage, '2'), {
    searchHistory:['two'], 'posts:nv:sm9':[{text:'猫'}], 'position:nv:sm9':12.5,
    'replays:nv:sm9':[1,2,0], historyPaused:false, scrollingComments:true, sponsorBlock:false, subscriptions:'broken'
  });
  assert.deepEqual(browserData(storage, '3'), {});
});
