import { api } from './client.js';
import { $, data, el, info, menuItem, clamp, copy } from './ui.js';
import { sampleId } from './telemetry.js';
import { currentAudio, volumeStats } from './tracks.js';

const video = $('#video');
const panel = $('#nerd-stats');
const rows = ['Video ID / sCPN', 'Viewport / Frames', 'Current / Optimal Res', 'Volume / Normalized',
  'Codecs', 'Color', 'Connection Speed', 'Network Activity', 'Buffer Health', 'Mystery Text', 'Date'];
const values = rows.map(name => {
  const value = el('dd');
  panel.querySelector('dl').append(el('dt','',name), value);
  return value;
});
const filename = url => decodeURIComponent(new URL(url, location.href).pathname.split('/').pop());
let session, interval, request, source, details, previous;

async function inspect(url) {
  source = url;
  details = null;
  previous = null;
  request?.abort();
  const controller = request = new AbortController();
  try {
    const response = await api(url, {signal:controller.signal});
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (!controller.signal.aborted) details = result;
  } catch {
    if (!controller.signal.aborted) details = {};
  }
}

function measurements() {
  const {buffered, currentTime, duration, currentSrc} = video;
  let ahead = 0, total = 0;
  for (let i = 0; i < buffered.length; i++) {
    const start = buffered.start(i), end = buffered.end(i);
    if (start <= currentTime && currentTime <= end) ahead = end - currentTime;
    total += end - start;
  }
  // Prefer completed transfers for this file. During a long range request
  // approximate activity from newly buffered seconds and average file bitrate.
  const entries = performance.getEntriesByName(currentSrc).filter(e => e.transferSize && e.responseEnd > e.responseStart);
  const last = entries.at(-1);
  const now = performance.now();
  let speed = 'Unavailable', activity = 'Unavailable';
  if (last) speed = Math.round(last.transferSize * 8 / (last.responseEnd - last.responseStart)) + ' Kbps';
  else if (navigator.connection?.downlink) speed = '≈ ' + Math.round(navigator.connection.downlink * 1000) + ' Kbps';
  if (previous) {
    const bytes = entries.filter(e => e.responseEnd > previous.time).reduce((sum,e) => sum + e.transferSize, 0);
    if (bytes) activity = Math.round(bytes / 1024) + ' KB';
    else if (details?.size && duration > 0) {
      const estimate = Math.max(0, total - previous.total) / duration * details.size;
      activity = estimate ? '≈ ' + Math.round(estimate / 1024) + ' KB' : '0 KB';
    } else if (last) activity = '0 KB';
  }
  previous = {total, time:now};
  return [speed, activity, ahead.toFixed(2) + ' s'];
}

function refresh() {
  const {videoWidth:w, videoHeight:h, clientWidth, clientHeight, currentSrc} = video;
  if (currentSrc) {
    const params = new URLSearchParams({file:filename(currentSrc)});
    const audio = data.audio[currentAudio()];
    if (audio) params.set('dub', filename(audio.url));
    const url = '/videos/' + encodeURIComponent(info.id) + '/stats?' + params;
    if (url !== source) inspect(url);
  }
  const quality = video.getVideoPlaybackQuality?.();
  const frames = quality ? quality.droppedVideoFrames + ' dropped of ' + quality.totalVideoFrames : 'Unavailable';
  const viewport = clientWidth + '×' + clientHeight + ' ×' + devicePixelRatio;
  const target = Math.min(clientHeight, clientWidth * h / w) * devicePixelRatio;
  const heights = [...data.sources.map(item => item.height), h].filter(Boolean).sort((a,b) => a-b);
  const optimal = heights.find(height => height >= target) || heights.at(-1);
  const size = height => Math.round(height * w / h) + '×' + height + (info.fps ? '@' + Math.round(info.fps) : '');
  const state = video.ended ? 'ended' : video.paused ? 'paused' : video.seeking ? 'seeking' :
    video.readyState < 3 ? 'buffering' : 'playing';
  const mystery = state + ' · t:' + video.currentTime.toFixed(2) + ' · rate:' + video.playbackRate +
    ' · ready:' + video.readyState + ' · net:' + video.networkState;
  const missing = details ? 'Unavailable' : 'Loading…';
  const stats = [info.id + ' / ' + session, viewport + ' / ' + frames,
    h ? size(h) + ' / ' + size(optimal) : 'Unavailable', volumeStats(),
    [details?.video,details?.audio].filter(Boolean).join(' / ') || missing, details?.color || missing,
    ...measurements(), mystery, new Date().toLocaleString()];
  values.forEach((node,i) => { node.textContent = stats[i]; });
}

export function toggleStats() {
  panel.hidden = !panel.hidden;
  if (panel.hidden) {
    clearInterval(interval);
    request?.abort();
    source = null;
  } else {
    session ??= sampleId().replaceAll('-', '').slice(0, 16);
    refresh();
    interval = setInterval(refresh, 1000);
  }
}
$('#nerd-stats button').onclick = toggleStats;

// Keep this menu inside the player so it also works in full screen.
const menu = el('div','popup context');
menu.hidden = true;
$('#player').append(menu);
function close() { menu.hidden = true; }
document.addEventListener('pointerdown', e => { if (!menu.contains(e.target)) close(); });
menu.onkeydown = e => {
  if (e.key !== 'Escape') return;
  e.preventDefault();
  close();
  $('#player').focus({preventScroll:true});
};
video.oncontextmenu = event => {
  if (!info.local || event.shiftKey) return;
  event.preventDefault();
  const stats = menuItem('chart', panel.hidden ? 'Stats for nerds' : 'Hide stats for nerds', toggleStats);
  menu.replaceChildren(menuItem('share','Copy video URL at current time', () =>
    copy(location.origin + info.url + '&t=' + Math.floor(video.currentTime))), stats);
  menu.onclick = close;
  menu.hidden = false;
  const box = $('#player').getBoundingClientRect();
  menu.style.left = clamp(event.clientX - box.left, 0, box.width - menu.offsetWidth) + 'px';
  menu.style.top = clamp(event.clientY - box.top, 0, box.height - menu.offsetHeight) + 'px';
  stats.focus({preventScroll:true});
};
