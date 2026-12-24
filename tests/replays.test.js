import assert from 'node:assert/strict';
import test from 'node:test';
import { createWatchHistory } from '../website/static/history.js';
import { trackReplays } from '../website/static/replays.js';

function player(values = {}) {
  const video = Object.assign(new EventTarget(), {duration:120, currentTime:0, paused:true});
  const storage = {
    get:(key, fallback) => structuredClone(values[key] ?? fallback),
    set:(key, value) => { values[key] = structuredClone(value); }
  };
  const events = new EventTarget();
  const watchHistory = createWatchHistory(storage);
  const graph = {};
  const replays = trackReplays(video, {
    id:'one', storage, storagePrefix:'account:', events, watchHistory,
    draw(path, peak) { Object.assign(graph, {path, peak}); }
  });
  function emit(type, time) {
    if (type === 'playing') video.paused = false;
    if (type === 'pause') video.paused = true;
    if (time !== undefined) video.currentTime = time;
    video.dispatchEvent(new Event(type));
  }
  return {replays, emit, video, values, events, graph, storage};
}

test('Playback counts each portion once across updates, buffering and pauses', () => {
  const {emit, replays, values} = player();
  emit('playing');
  emit('timeupdate', .6);
  emit('timeupdate', .8);
  emit('waiting', .9);
  emit('playing', .9);
  emit('pause', 1.2);
  emit('playing');
  emit('timeupdate', 4);
  assert.deepEqual(values['replays:one'].slice(0, 5), [1,1,1,1,0]);
  assert.equal(replays.label(1), '1 play');
  assert.equal(replays.label(6), '0 plays');
});

test('Seeking skips gaps, scrubbing adds no plays and a second pass survives reload', () => {
  const {emit, replays, values} = player();
  emit('seeking', 50);
  emit('seeked');
  emit('timeupdate', 60);
  assert.equal(replays.label(55), '');
  emit('playing', 60);
  emit('timeupdate', 64);
  emit('seeking', 90);
  emit('timeupdate', 90);
  emit('seeked');
  emit('timeupdate', 91);
  emit('seeking', 61);
  emit('seeked');
  emit('pause', 63);
  assert.equal(replays.label(60), '1 play');
  assert.equal(replays.label(61), 'Most replayed · 2 plays');
  assert.equal(replays.label(63), '1 play');
  assert.equal(replays.label(85), '0 plays');
  assert.equal(replays.label(90), '1 play');
  assert.equal(player(values).replays.label(62), 'Most replayed · 2 plays');
});

test('Loops count new passes, including the last portion, without inventing a peak on a tie', () => {
  const {emit, replays, graph, video} = player();
  assert.equal(graph.path, '');
  video.loop = true;
  video.played = {length:1, end:() => video.duration};
  emit('playing');
  emit('timeupdate', 119.4);
  emit('seeking', 0);
  const flat = graph.path;
  assert.ok(flat);
  emit('seeked');
  emit('timeupdate', 1);
  assert.equal(graph.peak, 2);
  assert.notEqual(graph.path, flat);
  assert.equal(replays.label(120), '1 play');
  emit('ended', 120);
  assert.equal(replays.label(120), '2 plays');
  assert.equal(graph.path, flat);
});

test('Jumping to the start with loop enabled does not count the rest of the video', () => {
  const {emit, video, replays} = player();
  video.loop = true;
  video.played = {length:1, end:() => 2};
  emit('playing');
  video.currentTime = 2;
  replays.beforeSeek();
  emit('seeking', 0);
  emit('seeked');
  emit('timeupdate', 1);
  assert.equal(replays.label(0), 'Most replayed · 2 plays');
  assert.equal(replays.label(1), '1 play');
  assert.equal(replays.label(2), '0 plays');
  emit('seeking', 0);
  assert.equal(replays.label(2), '0 plays');
});

test('Pausing and clearing history in another tab stop an open player from restoring old counts', () => {
  const {values, emit, replays, events, graph} = player();
  const change = key => events.dispatchEvent(Object.assign(new Event('storage'), {key:'account:' + key}));
  emit('playing');
  emit('timeupdate', 2);
  values.historyPaused = true;
  change('historyPaused');
  emit('timeupdate', 5);
  assert.equal(replays.label(1), '1 play');
  assert.equal(replays.label(3), '0 plays');
  values.historyPaused = false;
  change('historyPaused');
  emit('timeupdate', 6);
  assert.equal(replays.label(5), '1 play');
  delete values['replays:one'];
  change('replays:one');
  emit('timeupdate', 7);
  assert.equal(graph.path, '');
  assert.equal(values['replays:one'], undefined);
});

test('Invalid data is ignored, long videos stay bounded and leaving saves the final crossing', () => {
  const {video, emit, graph, values, events} = player({'replays:one':Array(120).fill('bad')});
  video.duration = Infinity;
  emit('playing');
  emit('timeupdate', 2);
  assert.equal(graph.path, '');
  video.duration = 72000;
  video.currentTime = 60;
  events.dispatchEvent(new Event('pagehide'));
  assert.equal(values['replays:one'].length, 720);
  assert.deepEqual(values['replays:one'].slice(0, 2), [1,0]);
  assert.doesNotMatch(graph.path, /NaN|Infinity/);
});

test('Storage failure leaves playback counts available in memory', () => {
  const {emit, storage, replays} = player();
  let attempts = 0;
  storage.set = () => { attempts++; return false; };
  emit('playing');
  emit('timeupdate', 1);
  emit('timeupdate', 2);
  assert.equal(attempts, 1);
  assert.equal(replays.label(0), '1 play');
  assert.equal(replays.label(1), '1 play');
});
