import assert from 'node:assert/strict';
import test from 'node:test';
import { createSegmentLoop, parseTime, validRange } from '../website/static/segments.js';

test('Segment inputs accept seconds and timestamps only within the video', () => {
  assert.equal(parseTime('3.5'), 3.5);
  assert.equal(parseTime('02:01.123'), 121.123);
  assert.equal(parseTime('1:02:03'), 3723);
  for (const text of ['-1', '1:60', '1e2', '', '1:2:3:4', '0:1.1111', '3:']) {
    assert.ok(Number.isNaN(parseTime(text)));
  }
  assert.ok(validRange(9.9, 10, 10));
  for (const [start, end] of [[0,0],[1,0],[0,11],[-1,3],[0,NaN],[2,2.01]]) {
    assert.equal(validRange(start, end, 10), false);
  }
});

test('A–B loop checks the media clock, reschedules after a rate change and stops on clear', t => {
  t.mock.timers.enable({apis:['setTimeout']});
  const video = Object.assign(new EventTarget(), {duration:20, readyState:4, playbackRate:1});
  const seek = t.mock.fn(time => { video.currentTime = time; });
  const loop = createSegmentLoop(video, seek, () => {});
  assert.equal(loop.set(10, 9), false);
  assert.equal(loop.set(3, 5), true);
  assert.equal(video.currentTime, 3);
  video.dispatchEvent(new Event('seeked'));
  video.currentTime = 4;
  t.mock.timers.tick(2000);
  assert.equal(video.currentTime, 4);
  video.playbackRate = 2;
  video.dispatchEvent(new Event('ratechange'));
  video.currentTime = 5;
  t.mock.timers.tick(500);
  assert.equal(video.currentTime, 3);
  video.dispatchEvent(new Event('seeked'));
  loop.clear();
  video.currentTime = 7;
  t.mock.timers.tick(2000);
  video.dispatchEvent(new Event('timeupdate'));
  assert.equal(video.currentTime, 7);
  assert.equal(seek.mock.callCount(), 2);
});
