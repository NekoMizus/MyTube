// About one sample per second, with enough detail for short clips and a
// fixed upper bound on browser storage even for multi-hour videos.
const columns = 120, maxSamples = 720;

function replayCounts(storage, id) {
  const saved = storage.get('replays:' + id, []);
  if (Array.isArray(saved) && saved.length >= columns && saved.length <= maxSamples &&
      saved.every(n => Number.isSafeInteger(n) && n >= 0)) return saved;
  return [];
}

// A repeated chorus alone shouldn't count as another listen. Count a pass
// when at least half the sampled portions have been played that many times.
export function estimatedPlays(storage, id) {
  const counts = replayCounts(storage, id);
  return counts.slice().sort((a,b) => a - b)[Math.floor(counts.length / 2)] || 0;
}

export function trackReplays(video, {id, storage, storagePrefix, watchHistory, draw, events = window}) {
  const key = 'replays:' + id;
  let counts, peak, previous = null;
  let writable = true;

  function read() {
    return replayCounts(storage, id);
  }

  function render(next) {
    const highest = Math.max(0, ...next);
    counts = highest ? next : [];
    peak = highest > 1 && counts.some(n => n < highest) ? highest : 0;
    draw(highest ? heatmapPath(counts, peak) : '', peak, label);
  }

  function label(time) {
    if (!counts.length || !Number.isFinite(video.duration) || video.duration <= 0 || !Number.isFinite(time)) return '';
    const index = Math.min(counts.length - 1, Math.floor(time / video.duration * counts.length));
    const plays = counts[index];
    const most = peak && plays === peak ? 'Most replayed · ' : '';
    return most + plays + (plays === 1 ? ' play' : ' plays');
  }

  function start() {
    previous = video.paused || video.seeking || watchHistory.paused ? null : video.currentTime;
  }

  function record(from, to) {
    const {duration} = video;
    if (from === null || !(to > from) || !Number.isFinite(duration) || duration <= 0) return;

    // Count a portion when playback crosses its midpoint. Pausing, buffering
    // or changing the rate within a portion cannot count it twice.
    const size = counts.length || Math.min(maxSamples, Math.max(columns, Math.round(duration)));
    const first = Math.round(from / duration * size);
    const end = Math.min(size, Math.round(to / duration * size));
    if (first >= end || watchHistory.paused) return;

    // Merge with other tabs. If storage fills up, keep this session in memory.
    const latest = writable ? read() : counts;
    const next = latest.length === size ? latest : Array(size).fill(0);
    for (let i = first; i < end; i++) next[i]++;
    if (writable) writable = storage.set(key, next) !== false;
    render(next);
  }

  function sample() {
    if (previous === null || video.seeking) return;
    const time = video.currentTime;
    record(previous, time);
    previous = time;
  }

  function stop() {
    previous = null;
  }

  function finish() {
    sample();
    stop();
  }

  video.addEventListener('playing', start);
  video.addEventListener('seeked', start);
  video.addEventListener('timeupdate', sample);
  for (const name of ['pause', 'ended', 'waiting']) video.addEventListener(name, finish);
  for (const name of ['emptied', 'error']) video.addEventListener(name, stop);
  video.addEventListener('seeking', () => {
    // Native loop jumps to zero without a final timeupdate or ended event.
    // Player-initiated seeks already finished the interval before jumping.
    if (previous !== null && video.loop && video.currentTime === 0) {
      const played = video.played;
      if (played.length && played.end(played.length - 1) >= video.duration) record(previous, video.duration);
    }
    stop();
  });
  events.addEventListener('pagehide', sample);
  events.addEventListener('pageshow', event => {
    if (event.persisted) { render(read()); start(); }
  });
  events.addEventListener('storage', event => {
    if (!event.key || event.key === storagePrefix + key) {
      render(read());
      if (!counts.length) stop();
    }
    if (event.key === storagePrefix + 'historyPaused') {
      start();
      if (previous !== null) watchHistory.record(id);
    }
    if (event.key === storagePrefix + 'history' && !watchHistory.recent.includes(id)) {
      stop();
      if (counts.length) render([]);
    }
  });
  render(read());
  return {label, beforeSeek:finish};
}

// Group samples by their centers, preserving narrow peaks. Quadratic curves
// connect adjacent heights without overshooting the actual maximum.
function heatmapPath(counts, peak) {
  const heights = Array(columns).fill(0);
  counts.forEach((plays, i) => {
    if (!plays) return;
    const column = Math.floor((i + .5) * columns / counts.length);
    const height = peak ? 12 + Math.round(86 * (plays - 1) / (peak - 1)) : 12;
    heights[column] = Math.max(heights[column], height);
  });
  let path = 'M0 100 V' + (100 - heights[0]);
  for (let i = 0; i < columns; i++) {
    const next = heights[i + 1] ?? heights[i];
    path += ` Q${i + .5} ${100 - heights[i]} ${i + 1} ${100 - (heights[i] + next) / 2}`;
  }
  return path + ' V100 Z';
}
