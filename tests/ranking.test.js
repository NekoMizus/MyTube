import assert from 'node:assert/strict';
import test from 'node:test';
import { homePages, rank, shuffle } from '../src/static/ranking.js';

const now = 1700000000;
const reference = {id:'first', title:'The art of cooking', tags:['Food'], channel_id:'cook', duration:300,
  commenters:[0, 1], playlists:['one'], next_ids:['next']};
const next = {id:'next', title:'Cooking for two', tags:['food'], channel_id:'cook', duration:290, commenters:[0],
  playlists:['one'], local:true, view_count:300, like_count:50, comment_count:5, channel_follower_count:90, timestamp:now};
const other = {id:'other', title:'Learn piano', tags:['music'], channel_id:'music', duration:60, view_count:100,
  like_count:2, comment_count:1, channel_follower_count:15, timestamp:now - 86400 * 365};
const state = {history:['first','other'], liked:new Set(['other']), subscribed:new Set(['next']), partial:new Set(['next'])};

for (const name of ['channel','keywords','tags','recency','views','like_count','like_ratio','comments','commenters',
                    'subscribers','subscribed','duration','partial','unwatched','easy','playlists','next','novelty','velocity']) {
  test('Positive and negative weights for ' + name, () => {
    const [best, worst] = name === 'novelty' ? [other, next] : [next, other];
    assert.equal(rank([worst, best], {[name]:5}, state, reference, now)[0], best);
    assert.equal(rank([best, worst], {[name]:-5}, state, reference, now)[0], worst);
  });
}

test('Home combines the history window with independent likes and skips self-matches', () => {
  const alt = {id:'alt', channel_id:'music'};
  const items = [alt, next, reference, other];
  assert.equal(rank(items, {channel:8, history:1}, state)[0], next);
  assert.equal(rank(items, {channel:8, history:1, likes:2}, state)[0], alt);
  assert.equal(rank(items, {channel:8, history:0, likes:1}, state)[0], alt);
  assert.equal(rank(items, {channel:8, history:2}, state)[0], alt);
  assert.equal(rank([other, next, reference], {channel:8, history:0, likes:2}, state)[0], other);
  assert.deepEqual(rank(items, {}, state), items);
});

test('Watch uses only the current video, even with Home shuffle and likes enabled', () => {
  const alt = {id:'alt', channel_id:'music'};
  const items = [alt, next];
  const settings = {channel:3, likes:10, history:2, random:1, shuffle_count:200, page_size:1};
  assert.deepEqual(rank(items, settings, state, reference), [next, alt]);
  assert.deepEqual(items, [alt, next]);
  assert.deepEqual(shuffle(items, () => 0), [next, alt]);
  assert.deepEqual(rank(items, settings, state).sort((a,b) => a.id.localeCompare(b.id)), items);
});

test('Home shuffles each ranked group once, only when its first page is reached', () => {
  const items = Array.from({length:403}, (_, i) => ({id:String(i), view_count:i}));
  const weights = {views:1, shuffle_count:200, page_size:50};
  const ranked = rank(items, weights, state);
  let draws = 0;
  const page = homePages(ranked, weights, () => { draws++; return 0; });
  const first = page(1);
  assert.equal(first.pages, 9);
  assert.equal(first.items.length, 50);
  assert.equal(draws, 199);
  const top = [1,2,3,4].flatMap(n => page(n).items);
  assert.deepEqual(top, [...ranked.slice(1,200), ranked[0]]);
  assert.equal(draws, 199);
  const next = [5,6,7,8].flatMap(n => page(n).items);
  assert.deepEqual(next, [...ranked.slice(201,400), ranked[200]]);
  assert.equal(draws, 398);
  assert.deepEqual(page(9).items, [items[1], items[0], items[2]]);
  assert.deepEqual(page(1), first);
  assert.equal(draws, 400);
  assert.deepEqual(ranked, items.slice().reverse());
});

test('Custom pages cross shuffle boundaries and preserve the order under filters', () => {
  const items = [1,2,3,4,5,6,7,8,9,10];
  const page = homePages(items, {shuffle_count:3, page_size:4}, () => 0);
  const odd = n => n % 2 === 1;
  assert.deepEqual(page(1, odd).items, [3,1,5,9]);
  assert.deepEqual(page(1).items, [2,3,1,5]);
  assert.deepEqual(page(2).items, [6,4,8,9]);
  assert.deepEqual(page(3).items, [7,10]);
  assert.deepEqual(page(1, null, (a,b) => b - a).items, [10,9,8,7]);
  assert.deepEqual(page(3, odd), {page:2, pages:2, items:[7]});
  assert.deepEqual(page(2, () => false), {page:1, pages:0, items:[]});
  assert.deepEqual(page(1).items, [2,3,1,5]);
});

test('Rank order and the full shuffle option bypass grouped shuffling', () => {
  for (const settings of [{shuffle_count:0}, {shuffle_count:1}, {shuffle_count:3, random:1}]) {
    const page = homePages([4,2,1,3], {...settings, page_size:2}, assert.fail);
    assert.deepEqual(page(1).items, [4,2]);
    assert.deepEqual(page(2).items, [1,3]);
  }
});

test('Creator matching ignores placeholders, folds handles and preserves case-sensitive channel IDs', () => {
  const unknown = {id:'missing', channel:'Local video', unknown_channel:true};
  const match = {id:'other', uploader_id:'@Music'};
  const list = [next, unknown, match];
  const weights = {channel:10};
  assert.deepEqual(rank(list, weights, state, {...unknown, id:'current'}), list);
  assert.equal(rank(list, weights, state, {id:'current', uploader_id:'@music'})[0], match);
  assert.deepEqual(rank([unknown, next], weights, state, {id:'current', channel_id:'COOK'}), [unknown, next]);
});
