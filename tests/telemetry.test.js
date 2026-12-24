import assert from 'node:assert/strict';
import test from 'node:test';
import { completion, periods, sentiment, track } from '../website/static/telemetry.js';
import { rank } from '../website/static/ranking.js';

test('No consent installs no listeners and reads no player state', () => {
  assert.doesNotThrow(() => track(null, null, {tracking:{}}, null));
});

test('Use local time at the clock and calendar boundaries', () => {
  assert.deepEqual(periods(new Date(2026, 2, 31, 23, 59)), {time:5, weekday:2, season:0});
  assert.deepEqual(periods(new Date(2026, 3, 1, 0)), {time:0, weekday:3, season:1});
});

test('Completion uses played ranges, ignores seeks, and recognizes short and long meaningful plays', () => {
  const ranges = {length:2, start:i => [0, 90][i], end:i => [5, 100][i]};
  assert.deepEqual(completion({duration:100, played:ranges}), {percent:15, meaningful:false});
  assert.deepEqual(completion({duration:Infinity, played:ranges}), undefined);
  const short = {length:1, start:() => 0, end:() => 5};
  assert.deepEqual(completion({duration:10, played:short}), {percent:50, meaningful:true});
  const long = {length:1, start:() => 20, end:() => 50};
  assert.deepEqual(completion({duration:1000, played:long}), {percent:3, meaningful:true});
});

test('Local comments are reduced to a signed score including simple negation', () => {
  const lexicon = {positive:['great','love','👍'], negative:['bad'], negation:['not',"don't"]};
  assert.equal(sentiment('Great! 👍', lexicon), 100);
  assert.equal(sentiment('I don’t love it', lexicon), -100);
  assert.equal(sentiment('not bad', lexicon), 100);
  assert.equal(sentiment('negative and positive', lexicon), 0);
  assert.equal(sentiment('great, bad', lexicon), 0);
});

test('Only enabled telemetry points and the current local bucket affect ordering', () => {
  const welcome = {id:'a', signals:{time:[0,1,0,0,0,0], sentiment:1}};
  const other = {id:'b', signals:{fatigue:-0.5}};
  const state = {history:[], liked:new Set(), partial:new Set(), subscribed:new Set()};
  const items = [other, welcome];
  const sorted = (weights, hour=12) => rank(items, weights, state, null, new Date(2026,0,1,hour).getTime()/1000)[0];
  assert.equal(sorted({time:5}, 5), welcome);
  assert.equal(sorted({time:5}), other);
  assert.equal(sorted({sentiment:2}), welcome);
  assert.equal(sorted({fatigue:3}), welcome);
  assert.equal(sorted({}), other);
});
