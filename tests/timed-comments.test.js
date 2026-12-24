import assert from 'node:assert/strict';
import test from 'node:test';
import { firstVisible, proseTokens, timedComments } from '../website/static/timed-comments.js';

const cues = (...texts) => Array.from(timedComments(texts.map(text => ({text}))));

test('Single timestamps work before, inside or after the message', () => {
  assert.deepEqual(cues('0:00 Hello', 'Listen [1:23] closely', 'So good! 1:05:09', '90:02 日本語'), [
    [0, 'Hello'], [83, 'Listen closely'], [3909, 'So good!'], [5402, '日本語']
  ]);
});

test('Multiple timestamps split a message, including lists with trailing times', () => {
  assert.deepEqual(cues('0:00 - Intro\n0:45 Chorus 1:02:03 — Ending', 'First 0:03, second 0:04'), [
    [0, 'Intro'], [45, 'Chorus'], [3723, 'Ending'], [3, 'First'], [4, 'second']
  ]);
  assert.deepEqual(cues('0:05 first 0:06 0:07 last'), [[5, 'first'], [7, 'last']]);
});

test('Links, invalid clocks and untimed comments never create cues', () => {
  assert.deepEqual(cues('No time', '0:60', '1:99:00 broken', '0:30:79 invalid', 'https://example.org/1:23',
    '0:01', '', null), []);
  assert.deepEqual(Array.from(proseTokens('https://example.org/1:23 0:15')).map(mark => mark.time), [null,15]);
});

test('Explicit offsets including zero take precedence, and post dates never act as offsets', () => {
  const rows = [{text:'0:40 is even better', playback_time:0, timestamp:1234},
    {text:'Hi\nthere', playback_time:1.234}, {text:'Ordinary', timestamp:4}, {playback_time:1},
    {text:'0:02 Reply', parent:'1', local:true}, {text:'bad', playback_time:-3}];
  assert.deepEqual(Array.from(timedComments(rows)), [[0, '0:40 is even better'], [1.234, 'Hi there'], [2, 'Reply']]);
});

test('Seeking skips expired messages but keeps the whole active group', () => {
  const messages = [[0,'intro'],[4,'one'],[4,'two'],[30,'later']];
  assert.equal(firstVisible(messages, 9.99), 1);
  assert.equal(firstVisible(messages, 10), 3);
  assert.equal(firstVisible(messages, 0), 0);
  assert.equal(firstVisible(messages, 50), 4);
});
