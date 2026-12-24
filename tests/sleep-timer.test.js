import assert from 'node:assert/strict';
import test from 'node:test';
import { createSleepTimer } from '../website/static/sleep-timer.js';

function player(t, storage = new Map(), key = 'account:sleepTimer') {
  const events = new EventTarget();
  events.sessionStorage = {
    getItem:key => storage.get(key) ?? null,
    setItem:(key, value) => storage.set(key, value),
    removeItem:key => storage.delete(key)
  };
  const video = Object.assign(new EventTarget(), {
    paused:true, readyState:4,
    pause() { emit('pause'); }
  });
  function emit(type) {
    if (type === 'play' || type === 'playing') video.paused = false;
    if (type === 'pause') video.paused = true;
    video.dispatchEvent(new Event(type));
  }
  const updates = [];
  const onExpire = t.mock.fn();
  const timer = createSleepTimer(video, {
    key, events, now:Date.now, update:seconds => updates.push(seconds), onExpire
  });
  return {video, timer, events, emit, updates, onExpire};
}

test('Sleep timer starts off, pauses once and stays off on replay', t => {
  t.mock.timers.enable({apis:['Date','setTimeout']});
  const {video, timer, emit, updates, onExpire} = player(t);
  emit('playing');
  t.mock.timers.tick(3600000);
  assert.deepEqual(updates, [0]);
  assert.equal(video.paused, false);
  timer.setMinutes(1);
  t.mock.timers.tick(59999);
  emit('timeupdate');
  assert.equal(updates.at(-1), 1);
  assert.equal(video.paused, false);
  t.mock.timers.tick(1);
  assert.equal(video.paused, true);
  assert.equal(timer.expired, true);
  assert.equal(updates.at(-1), 0);
  emit('play');
  emit('playing');
  t.mock.timers.tick(60000);
  assert.equal(timer.expired, false);
  assert.equal(video.paused, false);
  assert.equal(onExpire.mock.callCount(), 1);
});

test('Setting the timer during buffering waits for playable video', t => {
  t.mock.timers.enable({apis:['Date','setTimeout']});
  const {video, timer, emit, updates} = player(t);
  emit('playing');
  video.readyState = 2;
  emit('waiting');
  timer.setMinutes(1);
  t.mock.timers.tick(120000);
  emit('timeupdate');
  assert.equal(updates.at(-1), 60);
  video.readyState = 4;
  emit('playing');
  t.mock.timers.tick(60000);
  assert.equal(video.paused, true);
});

test('Paused, buffering and seeking time is excluded even across speed changes and loops', t => {
  t.mock.timers.enable({apis:['Date','setTimeout']});
  const {video, timer, emit, updates} = player(t);
  timer.setMinutes(1);
  t.mock.timers.tick(90000);
  emit('play');
  t.mock.timers.tick(90000);
  assert.deepEqual(updates, [0, 60]);
  emit('playing');
  for (const event of ['pause', 'waiting', 'seeking', 'emptied', 'error']) {
    t.mock.timers.tick(10000);
    emit(event);
    video.currentTime = 400;
    t.mock.timers.tick(90000);
    assert.equal(timer.expired, false);
    if (event === 'seeking') emit('seeked');
    emit('playing');
  }
  assert.equal(updates.at(-1), 10);
  video.playbackRate = 2;
  t.mock.timers.tick(5000);
  emit('seeking');
  video.currentTime = 0;
  emit('seeked');
  t.mock.timers.tick(4999);
  assert.equal(video.paused, false);
  t.mock.timers.tick(1);
  assert.equal(video.paused, true);
});

test('Replacing or cancelling a running timer clears the previous alarm', t => {
  t.mock.timers.enable({apis:['Date','setTimeout']});
  const {video, timer, emit, updates} = player(t);
  emit('playing');
  timer.setMinutes(1);
  t.mock.timers.tick(30000);
  timer.setMinutes(2);
  for (const invalid of [-1, .5, NaN, Infinity, 1441]) timer.setMinutes(invalid);
  t.mock.timers.tick(60000);
  emit('timeupdate');
  assert.equal(updates.at(-1), 60);
  timer.setMinutes(0);
  t.mock.timers.tick(120000);
  assert.equal(updates.at(-1), 0);
  assert.equal(video.paused, false);
});

test('Autoplay carries only unused time to the next player in this account and tab', t => {
  t.mock.timers.enable({apis:['Date','setTimeout']});
  const storage = new Map();
  const first = player(t, storage);
  first.timer.setMinutes(1);
  first.emit('playing');
  t.mock.timers.tick(15500);
  first.emit('ended');
  t.mock.timers.tick(5000);
  first.events.dispatchEvent(new Event('pagehide'));
  assert.equal(player(t, storage, 'other:sleepTimer').updates.at(-1), 0);
  const next = player(t, storage);
  assert.equal(next.updates.at(-1), 45);
  assert.equal(storage.size, 0);
  t.mock.timers.tick(70000);
  next.emit('playing');
  t.mock.timers.tick(44499);
  assert.equal(next.video.paused, false);
  t.mock.timers.tick(1);
  assert.equal(next.video.paused, true);
  next.events.dispatchEvent(new Event('pagehide'));
  first.events.dispatchEvent(Object.assign(new Event('pageshow'), {persisted:true}));
  assert.equal(first.updates.at(-1), 0);
});
