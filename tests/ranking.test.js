import assert from 'node:assert/strict';
import test from 'node:test';
import { createScorer, explainHome, homePages, rank, rankedHomePages, scoreBreakdown, shuffle } from '../website/static/ranking.js';

const now = 1700000000;
const reference = {id:'first', title:'The art of cooking', tags:['Food'], channel_id:'cook', duration:300,
  commenters:[0, 1], playlists:['one'], next_ids:['next']};
const next = {id:'next', title:'Cooking for two', tags:['food'], channel_id:'cook', duration:290, commenters:[0],
  playlists:['one'], local:true, view_count:300, like_count:50, comment_count:5, channel_follower_count:90, timestamp:now};
const other = {id:'other', title:'Learn piano', tags:['music'], channel_id:'music', duration:60, view_count:100,
  like_count:2, comment_count:1, channel_follower_count:15, timestamp:now - 86400 * 365};
const state = {history:['first','other'], liked:new Set(['other']), subscribed:new Set(['next']), partial:new Set(['next'])};

for (const name of ['channel','keywords','tags','recency','views','low_views','like_count','like_ratio','comments','commenters',
                    'subscribers','subscribed','duration','partial','unwatched','easy','playlists','next','novelty','velocity']) {
  test('Positive and negative weights for ' + name, () => {
    const [best, worst] = ['novelty', 'low_views'].includes(name) ? [other, next] : [next, other];
    const current = ['subscribed', 'partial', 'unwatched'].includes(name) ? null : reference;
    assert.equal(rank([worst, best], {[name]:5}, state, current, now)[0], best);
    assert.equal(rank([best, worst], {[name]:-5}, state, current, now)[0], worst);
  });
}

test('Low view count rewards known small audiences independently of popularity on Home and Watch', () => {
  const unseen = {id:'zero', view_count:0};
  const small = {id:'small', view_count:100};
  const popular = {id:'popular', view_count:1e9};
  const items = [popular, small, unseen];
  const weights = {views:1, low_views:4};
  for (const current of [null, reference]) {
    const {score} = createScorer(items, weights, state, current, now);
    assert.deepEqual(rank(items, weights, state, current, now), [unseen, small, popular]);
    assert.deepEqual(score(unseen).contributions, {low_views:4});
    assert.deepEqual(score(popular).contributions, {views:1});
    const {views, low_views} = score(small).contributions;
    assert.equal(views, Math.log1p(100) / Math.log1p(1e9));
    assert.ok(Math.abs(low_views - 2) < 0.01);
    for (const view_count of [undefined, null, -1, 10000]) {
      assert.equal(score({id:'other', view_count}).contributions.low_views, undefined);
    }
  }
});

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

test('Home scores retain the exact signed contributions used to rank each video', () => {
  const scores = new WeakMap();
  const item = {...next, signals:{fatigue:-0.5, time:[0.25,0,0,0,0,0]}};
  const weights = {history:1, channel:-6, duration:2, easy:0, fatigue:3, time:4};
  const time = new Date(2026, 0, 1, 2).getTime() / 1000;
  const ranked = rank([item, other, reference], weights, {...state, scores}, null, time);
  assert.deepEqual(ranked, [other, reference, item]);
  const {points, contributions} = scores.get(item);
  assert.deepEqual(contributions, {channel:-6, duration:2 * (290 / 300), fatigue:-1.5, time:1});
  assert.equal(points, Object.values(contributions).reduce((sum, value) => sum + value, 0));
  assert.deepEqual(scores.get(other), {points:0.4, contributions:{duration:0.4}});
  assert.equal(scores.get(reference).points, 0);
});

test('Scored zero and unscored Shuffle all are distinct', () => {
  const scores = new WeakMap();
  rank([other], {random:1}, {...state, scores});
  assert.ok(!scores.has(other));
  rank([other], {}, {...state, scores});
  assert.deepEqual(scores.get(other), {points:0, contributions:{}});
  rank([next], {random:1, channel:-6, easy:6}, {...state, scores}, reference);
  assert.deepEqual(scores.get(next), {points:0, contributions:{channel:-6, easy:6}});
});

test('Home traces weighted video comparisons without counting their points twice', () => {
  const scores = new WeakMap(), explanations = new WeakMap();
  const weights = {history:2, likes:2, channel:8, tags:-4, playlists:4, next:8, novelty:-2, unwatched:4};
  const items = [other, reference, next];
  rank(items, weights, {...state, scores, explanations}, null, now);
  const result = explanations.get(next)(next);
  assert.deepEqual(result.contributions, scores.get(next).contributions);
  assert.equal(result.points, scores.get(next).points);
  assert.equal(result.total, 4);
  assert.equal(result.related, false);
  assert.deepEqual(result.videos.map(v => [v.id, v.weight, v.played, v.liked, v.points]), [
    ['first', 1, true, false, 4], ['other', 3, true, true, -1.5]
  ]);
  assert.deepEqual(result.videos[0].contributions, {channel:2, tags:-1, playlists:1, next:2});
  assert.deepEqual(result.videos[1].contributions, {novelty:-1.5});
  assert.equal(result.points, 4 - 1.5 + 4);
  assert.deepEqual(result, {...createScorer(items, weights, state, null, now).explain(next), position:1, count:3});
});

test('Self-matches keep their original weight but never appear as contributors', () => {
  const viewer = {...state, history:['next', 'first'], liked:new Set(['next'])};
  const weights = {history:2, likes:2, channel:8, tags:-8};
  const {videos, total, points} = createScorer([reference, next], weights, viewer).explain(next);
  assert.equal(total, 4);
  assert.deepEqual(videos.map(v => v.id), ['first']);
  assert.deepEqual(videos[0].contributions, {channel:2, tags:-2});
  assert.equal(points, 0);
  assert.deepEqual(createScorer([next], weights, viewer).explain(next).videos, []);
});

test('Related scores ignore viewer activity and use only the current video for comparisons', () => {
  const scores = new WeakMap(), explanations = new WeakMap();
  const weights = {likes:5, history:2, random:1, keywords:6, duration:2, commenters:2, fatigue:3, time:4,
    partial:10, subscribed:10, unwatched:10, easy:1};
  const item = {...next, signals:{fatigue:-0.5, time:[0.25,0,0,0,0,0]}};
  const time = new Date(2026, 0, 1, 2).getTime() / 1000;
  rank([item, other], weights, {...state, scores, explanations}, reference, time);
  const result = explanations.get(item)(item);
  assert.equal(result.related, true);
  assert.equal(result.points, scores.get(item).points);
  assert.deepEqual(result.videos.map(v => v.id), ['first']);
  assert.deepEqual(result.videos[0].contributions, {keywords:1, duration:2 * (290 / 300), commenters:1});
  assert.deepEqual(result.contributions, {...result.videos[0].contributions, easy:1});
  assert.deepEqual(createScorer([item, other], weights, {}, reference, time).score(item), scores.get(item));
});

test('Detail levels show the biggest effects first and preserve the remaining subtotal', () => {
  const contributions = {easy:2, channel:-6, tags:1, unwatched:4, views:-0.25};
  const top = [['channel',-6], ['unwatched',4], ['easy',2]];
  assert.deepEqual(scoreBreakdown(contributions, 'low'), top.slice(0,1));
  assert.deepEqual(scoreBreakdown(contributions, 'medium'), [...top, ['other',0.75]]);
  assert.deepEqual(scoreBreakdown(contributions, 'high'), [...top, ['tags',1], ['views',-0.25]]);
  assert.deepEqual(scoreBreakdown({easy:2}, 'medium'), [['easy',2]]);
  assert.deepEqual(scoreBreakdown({}, 'low'), []);
});

test('Watch uses only the current video, even with Home shuffle and likes enabled', () => {
  const alt = {id:'alt', channel_id:'music'};
  const items = [alt, next];
  const settings = {channel:3, likes:10, history:2, random:1, shuffle_count:200, page_size:1};
  assert.deepEqual(rank(items, settings, state, reference), [next, alt]);
  assert.deepEqual(rank(items, settings, state, other), [alt, next]);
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

test('Diversity counts earlier creators and distinct tags in base rank order', () => {
  const items = [
    {id:'a', uploader_id:'@pets', tags:['Cats', 'cats', '  '], topic:'Dogs'},
    {id:'b', uploader_id:'@PETS', tags:[' cats ', 'dogs'], topic:'Cats'},
    {id:'c', uploader_id:'@pets', tags:['ＣＡＴＳ']},
    {id:'d', channel:'Local', unknown_channel:true},
    {id:'e', channel:'Local', unknown_channel:true}
  ];
  const weights = {diversity:1, creator_penalty:2, tag_penalty:0.1, shuffle_count:200};
  const scores = new WeakMap(), explanations = new WeakMap();
  const ranked = rank(items, weights, {...state, scores, explanations});
  assert.deepEqual(ranked.map(item => item.id), ['a','d','e','b','c']);
  assert.deepEqual(scores.get(items[1]).contributions, {creator_penalty:-2, tag_penalty:-0.2});
  const result = explanations.get(items[2])(items[2]);
  assert.deepEqual(result.contributions, {creator_penalty:-4, tag_penalty:-0.2});
  assert.equal(result.points, -4.2);
  assert.equal(result.position, 5);
  assert.deepEqual(rank(items, {...weights, diversity:0}, state), items);
  assert.deepEqual(rank(items, weights, state, reference), items);
  assert.deepEqual(rank(items, {...weights, creator_penalty:0, tag_penalty:0}, state), items);
});

test('Diversity refills the window, remembers finalized videos and never compounds penalties', () => {
  const items = Array.from({length:2003}, (_, i) => ({id:String(i), channel_id:'a'}));
  items[2000].channel_id = 'b';
  const scores = new WeakMap();
  const weights = {diversity:1, creator_penalty:2, shuffle_count:200};
  const ranked = rank(items, weights, {...state, scores});
  assert.deepEqual(ranked.slice(0, 200), items.slice(0, 200));
  assert.equal(ranked[200], items[2000]);
  assert.equal(scores.get(ranked[201]).points, -400);
  const preview = explainHome(items, items[200], weights, state);
  assert.equal(preview.position, 202);
  assert.equal(preview.points, -400);
  assert.equal(preview.contributions.creator_penalty, -400);
  assert.equal(scores.get(ranked[2002]).points, -4002);
  assert.equal(new Set(ranked).size, items.length);
});

test('Diversity forgets a creator after ten finalized groups, including with shuffling disabled', () => {
  const items = Array.from({length:13}, (_, i) => ({id:String(i), channel_id:i === 12 ? '0' : String(i)}));
  for (const shuffle_count of [1, 0]) {
    const scores = new WeakMap();
    const weights = {diversity:1, creator_penalty:2, shuffle_count};
    assert.deepEqual(rank(items, weights, {...state, scores}), items);
    assert.equal(scores.get(items[12]).points, 0);
  }
});

test('Diversity lowers base scores linearly and lets a lower scoring creator move up', () => {
  const items = Array.from({length:11}, (_, i) => ({id:String(i), channel_id:'a', local:true}));
  const alternative = {id:'b', channel_id:'b'};
  const weights = {easy:9, diversity:1, creator_penalty:2, shuffle_count:200};
  const scores = new WeakMap();
  const ranked = rank([alternative, ...items], weights, {...state, scores});
  assert.equal(ranked[5], alternative);
  for (const i of [0, 1, 5, 10]) assert.equal(scores.get(items[i]).points, 9 - 2 * i);
});

test('Diverse Home pages finalize on demand and stay stable across filters, redraws and sorts', () => {
  const items = Array.from({length:51}, (_, i) => ({id:String(i), tags:[i < 20 ? 'a' : 'b']}));
  const weights = {diversity:1, tag_penalty:0.5, shuffle_count:2, page_size:3};
  const scores = new WeakMap(), explanations = new WeakMap();
  const page = rankedHomePages(items, weights, {...state, scores, explanations}, () => 0);
  const first = page(1);
  assert.deepEqual(first.items, [items[1], items[0], items[21]]);
  assert.equal(explanations.get(items[21])(items[21]).position, 4);
  assert.equal(scores.get(items[2]).points, 0);
  const onlyA = item => item.tags[0] === 'a';
  const filtered = page(2, onlyA, null, true);
  assert.equal(scores.get(items[2]).points, -1);
  assert.equal(scores.get(items.at(-1)).points, 0);
  const byId = page(1, null, (a, b) => b.id - a.id);
  assert.equal(byId.items[0], items.at(-1));
  assert.ok(scores.get(items.at(-1)).points < 0);
  const all = page(17, null, null, true).items;
  assert.equal(new Set(all).size, items.length);
  assert.deepEqual(filtered.items, all.filter(onlyA).slice(0, 6));
  assert.deepEqual(page(1), first);
  assert.deepEqual(page(2).items, all.slice(3, 6));
  const randomScores = new WeakMap();
  rankedHomePages(items, {...weights, random:1}, {scores:randomScores}, assert.fail)(1);
  assert.ok(!randomScores.has(items[0]));
});

test('Custom pages cross shuffle boundaries and preserve the order under filters', () => {
  const items = [1,2,3,4,5,6,7,8,9,10];
  const page = homePages(items, {shuffle_count:3, page_size:4}, () => 0);
  const odd = n => n % 2 === 1;
  assert.deepEqual(page(1, odd).items, [3,1,5,9]);
  assert.deepEqual(page(1).items, [2,3,1,5]);
  assert.deepEqual(page(2).items, [6,4,8,9]);
  assert.deepEqual(page(3).items, [7,10]);
  assert.deepEqual(page(2, null, null, true).items, [...page(1).items, ...page(2).items]);
  assert.deepEqual(page(3, odd, null, true), {page:2, pages:2, items:[3,1,5,9,7]});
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
