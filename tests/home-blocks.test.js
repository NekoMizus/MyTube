import assert from 'node:assert/strict';
import test from 'node:test';
import { homeBlocks } from '../website/static/home-blocks.js';
import { homePages, rankedHomePages } from '../website/static/ranking.js';
import { estimatedPlays } from '../website/static/replays.js';

const video = (id, channel = id, fields = {}) => ({id, channel, ...fields});
const viewer = {
  recent:[], pageSize:50, creator:item => item.channel, subscribed:() => false,
  plays:() => assert.fail('unexpected access to replay data')
};

function build(modes, items, state = {}) {
  const settings = Object.fromEntries(Object.entries(modes).map(([name, mode]) => ['block_' + name, {mode}]));
  return homeBlocks(settings, {...viewer, ...state, byId:new Map(items.map(item => [item.id, item]))});
}

function rows(modes, items, state) {
  const blocks = build(modes, items, state);
  const picks = blocks.select(items.filter(blocks.include));
  return Object.fromEntries(blocks.layout(picks, true).rows);
}

test('Listening estimates need at least half the video, even when one section loops', () => {
  function estimate(values) {
    return estimatedPlays({get:key => key === 'replays:music' && values}, 'music');
  }
  const samples = Array(120).fill(0);
  samples.fill(100, 0, 59);
  assert.equal(estimate(samples), 0);
  samples[59] = 3;
  assert.equal(estimate(samples), 3);
  assert.equal(estimate(Array(121).fill(2)), 2);
  for (const invalid of [null, [], [1], Array(120).fill(-1), Array(120).fill('1'), Array(721).fill(4)]) {
    assert.equal(estimate(invalid), 0);
  }
});

test('Music recognizes topics and tags, counts only saved history and can ignore listens', () => {
  const song = video('a', 'artist', {topic:'Music'});
  const track = video('b', 'band', {tags:[' ＭＵＳＩＣ ']});
  const other = video('c', 'dj', {tags:['音楽']});
  const items = [song, track, other, video('d', 'Music'), video('e', 'dj', {topic:'Music', is_short:true})];
  const state = {recent:['a','b'], plays:id => ({a:1, b:4, c:100})[id]};
  assert.deepEqual(rows({music:'listens'}, items, state).block_music, [track, song, other]);
  assert.deepEqual(rows({music:'least'}, items, state).block_music, [other, song, track]);
  assert.deepEqual(rows({music:'home'}, items, {recent:['a','b']}).block_music, [song, track, other]);
  assert.deepEqual(rows({music:'listens'}, items).block_music, [song, track, other]);
});

test('Watch again follows browser history, skips missing items and shares no cards with music', () => {
  const a = video('a'), b = video('b'), song = video('c', 'a', {topic:'Music'});
  const items = [a,b,song];
  const state = {recent:['b','missing','c','a'], plays:id => id === 'a' ? 2 : 1};
  assert.deepEqual(rows({music:'home', again:'recent'}, items, state), {block_music:[song], block_again:[b,a]});
  assert.deepEqual(rows({again:'oldest'}, items, state).block_again, [a,song,b]);
  assert.equal(rows({again:'plays'}, items, state).block_again[0], a);
  assert.deepEqual(rows({again:'recent'}, items), {});
});

test('Discover skips subscriptions, unknown creators and watched channels, including hidden Shorts', () => {
  const watched = video('w', 'known', {is_short:true});
  const first = video('first', 'one', {channel_follower_count:250, view_count:1});
  const smaller = video('small', 'two', {channel_follower_count:10, view_count:12});
  const unknown = video('unknown');
  const items = [watched, video('other','known'), video('followed','sub'), video('no-name',null),
    unknown, first, video('repeat','one'), smaller];
  const state = {recent:['w'], subscribed:item => item.channel === 'sub'};
  assert.deepEqual(rows({creators:'small'}, items, state).block_creators, [smaller,first,unknown]);
  assert.deepEqual(rows({creators:'low_views', shorts:'unwatched'}, items, state).block_creators, [first,smaller,unknown]);
});

test('Shorts stay separate and their switch and unwatched filter apply before paging', () => {
  const short = video('a','sub',{is_short:true, view_count:3});
  const other = video('b','sub',{is_short:true, view_count:19});
  const regular = video('c','sub',{timestamp:20}), latest = video('d','sub',{timestamp:30});
  const items = [short,other,regular,latest];
  const state = {recent:['a','d'], subscribed:() => true};
  assert.deepEqual(rows({shorts:'popular',subscriptions:'latest'}, items, state),
    {block_shorts:[other,short],block_subscriptions:[latest,regular]});
  assert.deepEqual(rows({shorts:'unwatched',subscriptions:'unwatched'}, items, state),
    {block_shorts:[other],block_subscriptions:[regular]});
  const off = build({}, items, state);
  assert.deepEqual(items.filter(off.include), [regular,latest]);
  assert.deepEqual(off.layout([regular,latest],true), {regular:[regular,latest],rows:new Map()});
});

test('Block picks come from eligible videos across pages without duplicates, gaps or extra slots', () => {
  const items = Array.from({length:31}, (_, i) => video(String(i)));
  items[28].topic = items[29].topic = 'Music';
  const blocks = build({music:'home',again:'recent'}, items, {recent:['30'], pageSize:6});
  const page = homePages(items, {page_size:6,shuffle_count:4}, () => 0);
  const include = item => item !== items[28] && blocks.include(item);
  const get = n => page(n, include, null, false, blocks.select);
  const first = get(1);
  assert.equal(first.pages, 5);
  assert.equal(first.items.length, 6);
  assert.deepEqual(first.items.slice(0,2), [items[29],items[30]]);
  const all = [1,2,3,4,5].flatMap(n => get(n).items);
  assert.deepEqual(all, page(5, include, null, true, blocks.select).items);
  assert.deepEqual(new Set(all), new Set(items.filter(include)));
  assert.deepEqual(first, get(1));
  assert.deepEqual(page(1, item => item.topic === 'Music').items, [items[29],items[28]]);
});

test('Even a one-video page leaves room for the other enabled blocks on later pages', () => {
  const song = video('song', 'artist', {topic:'Music'});
  const short = video('short', 'creator', {is_short:true});
  const other = video('other');
  const items = [other, song, short];
  const blocks = build({shorts:'home', music:'home', again:'recent'}, items, {recent:['other'], pageSize:1});
  const page = homePages(items, {page_size:1});
  const keys = [1,2,3].map(n => {
    const result = page(n, blocks.include, null, false, blocks.select);
    assert.equal(result.items.length, 1);
    return [...blocks.layout(result.items, true).rows.keys()];
  });
  assert.deepEqual(keys, [['block_shorts'], ['block_music'], ['block_again']]);
});

test('Diversity finalizes promoted scores and block choices stay stable across manual page changes', () => {
  const items = Array.from({length:28}, (_, i) => video(String(i), i < 20 ? 'one' : 'two', {topic:'Music'}));
  const scores = new WeakMap();
  const state = {history:[], partial:new Set(), liked:new Set(), subscribed:new Set(), scores};
  const page = rankedHomePages(items, {page_size:12, shuffle_count:3, diversity:1, creator_penalty:1}, state, () => 0);
  function get(n) {
    const blocks = build({music:'home',again:'recent'}, items, {pageSize:12, recent:['27']});
    return page(n, blocks.include, null, false, blocks.select).items;
  }
  const first = get(1);
  assert.ok(scores.get(items[27]).points < 0);
  const all = [...first,...get(2),...get(3)];
  assert.equal(new Set(all).size, 28);
  assert.deepEqual(first, get(1));
});
