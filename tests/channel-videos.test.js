import assert from 'node:assert/strict';
import test from 'node:test';
import { channelVideos, uploadSection } from '../website/static/channel-videos.js';

const sources = [
  {channel_id:'studio', channel:'Atlas', uploader_id:'@atlas'},
  {channel_id:'nv:42', channel:'Atlas Japan'},
  {channel_id:'extra', channel:'Atlas', uploader_id:'@extra'}
];
const videos = [
  {id:'old', channel_id:'studio', timestamp:1, view_count:12},
  {id:'latest', channel_id:'studio', timestamp:3, view_count:8},
  {id:'middle', channel_id:'nv:42', timestamp:2, view_count:42},
  {id:'unrelated', channel_id:'other', timestamp:4}
];
function page(layout, items = videos) {
  return channelVideos({
    channel:'studio', channels:new Map([['studio', {layout, sources}]]),
    sourceKey:v => v.channel_id,
    owner:v => v.channel_id === 'other' ? 'other' : 'studio'
  }, items);
}

test('Combined lists sort across providers and identify same-name sources', () => {
  const { sorted, labels, total } = page('combined');
  assert.equal(total, 3);
  assert.deepEqual(sorted('Latest').map(v => v.id), ['latest','middle','old']);
  assert.deepEqual(sorted('Popular').map(v => v.id), ['middle','old','latest']);
  assert.deepEqual([...labels.values()], ['YouTube · Atlas · @atlas','Nico · Atlas Japan','YouTube · Atlas · @extra']);
});

test('Tabs sort only the selected source and default to a channel with visible uploads', () => {
  const { sorted, initial } = page('tabs');
  assert.equal(initial, 'studio');
  assert.deepEqual(sorted('Oldest','studio').map(v => v.id), ['old','latest']);
  assert.deepEqual(sorted('Latest','nv:42').map(v => v.id), ['middle']);
  assert.deepEqual(sorted('Latest','extra'), []);
  assert.equal(page('tabs', [videos[2]]).initial, 'nv:42');
});

test('Videos and Shorts split the selected source without losing sort order', () => {
  const short = {id:'first', channel_id:'studio', is_short:true, view_count:20};
  const second = {...short, id:'second', view_count:42};
  const { sorted } = page('tabs', [...videos, short, second]);
  const studio = sorted('Popular', 'studio');
  const options = {channel:'studio', canGetShorts:true};
  assert.deepEqual(uploadSection(studio, null, options).items.map(v => v.id), ['old', 'latest']);
  assert.deepEqual(uploadSection(studio, 'shorts', options).items, [second, short]);
  assert.equal(uploadSection([short], null, options).section, 'shorts');
  assert.deepEqual(uploadSection([], 'shorts', options), {items:[], section:'shorts'});
  const nico = sorted('Popular', 'nv:42');
  assert.deepEqual(uploadSection(nico, 'shorts', {channel:'studio'}), {items:nico});
});

test('Library feeds keep their original order and only offer a split when Shorts exist', () => {
  const items = [videos[1], {...videos[0], is_short:true}, videos[2]];
  assert.deepEqual(uploadSection(items, null, {}), {items, section:'all'});
  assert.deepEqual(uploadSection(items, 'shorts', {}).items, [items[1]]);
  assert.deepEqual(uploadSection(videos, 'shorts', {}), {items:videos});
});
