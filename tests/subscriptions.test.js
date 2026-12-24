import assert from 'node:assert/strict';
import test from 'node:test';
import { subscriptionFeed } from '../website/static/subscriptions.js';

const atlas = {channel_id:'a', channel:'Atlas', uploader_id:'@atlas'};
const brook = {channel_id:'b', channel:'Brook'};
const coast = {channel_id:'c', channel:'Coast'};
const directory = {
  channels:new Map([coast, brook, atlas].map(item => [item.channel_id, item])),
  owner:video => video.uploader_id === '@atlas' ? 'a' : video.channel_id
};

test('Manage lists each subscribed channel once, including channels without videos', () => {
  const first = {id:'one', channel_id:'a'};
  const second = {id:'two', uploader_id:'@atlas'};
  const videos = [first, {id:'other', channel_id:'b'}, second, {channel_id:'a', unknown_channel:true}];
  const feed = subscriptionFeed(directory, videos, item => item !== brook);
  assert.deepEqual(feed.profiles, [{item:atlas, total:2}, {item:coast, total:0}]);
  assert.deepEqual(feed.items, [first, second]);
});

test('Removing subscriptions updates the same channel list and video feed down to empty', () => {
  const videos = [{id:'one', channel_id:'a'}, {id:'two', channel_id:'b'}];
  const following = new Set([atlas, brook]);
  const feed = () => subscriptionFeed(directory, videos, item => following.has(item));
  assert.equal(feed().profiles.length, 2);
  following.delete(atlas);
  assert.deepEqual(feed(), {profiles:[{item:brook, total:1}], items:[videos[1]]});
  following.clear();
  assert.deepEqual(feed(), {profiles:[], items:[]});
});
