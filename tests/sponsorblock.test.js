import assert from 'node:assert/strict';
import test from 'node:test';
import { setImmediate } from 'node:timers/promises';
import { createSponsorBlock } from '../src/static/sponsorblock.js';

function player(t, fetch, values = {}) {
  const request = t.mock.method(globalThis, 'fetch', fetch);
  const video = Object.assign(new EventTarget(), {duration:100, currentTime:0});
  const button = {hidden:true, dataset:{url:'/watch/11111111111/sponsors'}, matches:() => false};
  const seek = t.mock.fn(time => { video.currentTime = time; });
  const setting = createSponsorBlock(video, button, seek, {
    get:(key, fallback) => values[key] ?? fallback,
    set:(key, value) => { values[key] = value; }
  });
  function move(time, event = 'timeupdate') {
    video.currentTime = time;
    video.dispatchEvent(new Event(event));
  }
  return {video, button, seek, move, request, setting};
}

test('Only a click skips the current sponsor, including overlaps and WebM rounding', async t => {
  const segments = [{start:5, end:11.2, duration:100}, {start:10, end:15.5, duration:0}, {start:22, end:30}];
  const {button, move, seek, video, request} = player(t, () => Response.json({segments}));
  move(6, 'seeking');
  await setImmediate();
  assert.equal(button.hidden, false);
  move(4, 'seeked');
  assert.equal(button.hidden, true);
  move(5);
  assert.equal(button.hidden, false);
  assert.equal(seek.mock.callCount(), 0);
  button.onclick();
  assert.equal(video.currentTime, 15.5);
  assert.equal(button.hidden, true);
  move(15.499);
  assert.equal(button.hidden, true);
  move(23);
  assert.equal(button.hidden, false);
  // Playback can leave the segment between timeupdate and activation.
  video.currentTime = 30;
  button.onclick();
  assert.equal(button.hidden, true);
  assert.equal(seek.mock.callCount(), 1);
  assert.equal(request.mock.callCount(), 1);
});

test('Ignore outdated timings and clamp a small duration difference at the end', async t => {
  const segments = [{start:0, end:10, duration:82}, {start:20, end:120}, {start:90, end:100.2, duration:100.2}];
  const {button, move, video} = player(t, () => Response.json({segments}));
  await setImmediate();
  assert.equal(button.hidden, true);
  move(22);
  assert.equal(button.hidden, true);
  move(95);
  assert.equal(button.hidden, false);
  button.onclick();
  assert.equal(video.currentTime, 100);
  assert.equal(button.hidden, true);
});

test('Disabling stops lookups and ignores late results, including after re-enabling', async t => {
  const values = {sponsorBlock:false};
  const first = Promise.withResolvers();
  const {setting, request, button} = player(t, () => first.promise, values);
  assert.equal(request.mock.callCount(), 0);
  setting.setEnabled(true);
  setting.setEnabled(false);
  assert.equal(request.mock.calls[0].arguments[1].signal.aborted, true);
  request.mock.mockImplementation(() => Response.json({segments:[]}));
  setting.setEnabled(true);
  first.resolve(Response.json({segments:[{start:0, end:30}]}));
  await setImmediate();
  assert.equal(button.hidden, true);
  assert.equal(values.sponsorBlock, true);
});

test('Offline playback keeps the button hidden and permits a later retry', async t => {
  const {setting, button, seek, request} = player(t, () => Promise.reject(new Error('Offline')));
  await setImmediate();
  assert.equal(button.hidden, true);
  assert.equal(seek.mock.callCount(), 0);
  setting.setEnabled(false);
  request.mock.mockImplementation(() => Response.json({segments:[{start:0, end:5}]}));
  setting.setEnabled(true);
  await setImmediate();
  assert.equal(button.hidden, false);
  setting.setEnabled(false);
  assert.equal(button.hidden, true);
});
