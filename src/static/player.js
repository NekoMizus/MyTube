import { $, data, info, el, icon, button, clock, clamp, storage, storagePrefix, watchHistory, search, shortcuts } from './ui.js';
import { closeSettings, setSpeed, setupBookmarks, setupLoop, setupSleepTimer, setupSponsorBlock } from './settings.js';
import { setVolume, toggleMute, captionStyle, toggleCaptions, transcript } from './tracks.js';
import { scoredLink } from './score-navigation.js';
import { syncSidebar } from './sidebar.js';
import { createScrollingComments } from './timed-comments.js';
import { trackReplays } from './replays.js';
import { timestamp } from './range-editor.js';
import { setupMiniplayer } from './miniplayer.js';

const video = $('#video');
const player = $('#player');
const timeline = $('#timeline');
let chapters = [];
const preview = $('#preview');
const ending = $('#ending');
const positionKey = 'position:' + info.id;
const duration = () => Number.isFinite(video.duration) ? video.duration : info.duration || 0;
// WebM seeks can land a millisecond before the requested timestamp.
const chapterAt = time => chapters.findLastIndex(c => c.start_time <= time + .002);
let remaining = false;
let dragging = false, resume = false;
let idleTimeout, feedbackTimeout, spinnerTimeout, countdown;
let panelType;
let next = data.related[0];
let lastSave = 0;
let pendingSeek;

function control(id, name, label) {
  const node = $(id);
  node.ariaLabel = node.dataset.tip = label;
  node.querySelector('use').setAttribute('href', '/static/icons.svg#' + name);
}

function showControls() {
  player.classList.remove('idle');
  clearTimeout(idleTimeout);
  if (!video.paused) idleTimeout = setTimeout(() => {
    if (!dragging && $('#settings-menu').hidden && !$('#controls').matches(':hover,:focus-within')) {
      player.classList.add('idle');
    }
  }, 2600);
}
player.onpointermove = showControls;
player.onpointerleave = event => {
  // Touch sends pointerleave before click. Let the first tap reveal idle controls.
  if (event.pointerType !== 'touch') showControls();
};
player.addEventListener('focusin', event => {
  if (event.target.matches(':focus-visible')) showControls();
});
player.addEventListener('click', event => {
  if (!event.detail || !event.target.closest('#controls button')) return;
  const touchVolume = event.target.closest('#mute') && (event.pointerType === 'touch' || matchMedia('(hover:none)').matches);
  (touchVolume ? $('#volume') : player).focus({preventScroll:true});
});

function feedback(text, symbol) {
  const node = $('#feedback');
  node.replaceChildren();
  if (symbol) node.append(icon(symbol));
  if (text) node.append(text);
  node.hidden = false;
  clearTimeout(feedbackTimeout);
  feedbackTimeout = setTimeout(() => node.hidden = true, 750);
}

const sleepTimer = setupSleepTimer(feedback);
const scrollToggle = $('#scroll-comments');
export const updateScrollingComments = scrollToggle &&
  createScrollingComments(video, $('#scrolling-comments'), scrollToggle, storage, data, feedback);

function savePosition() {
  if (!video.readyState || data.clip) return;
  storage.set(positionKey, video.ended || video.currentTime > duration() - 2 ? 0 : video.currentTime);
}

export function seek(time) {
  if (!video.readyState) {
    pendingSeek = time;
    return;
  }
  if (video.ended) control('#play','play','Play (k)');
  ending.hidden = true;
  clearInterval(countdown);
  replays.beforeSeek();
  video.currentTime = clamp(time, 0, duration());
  updateProgress();
}

function play() {
  if (!info.local) return;
  if (video.ended) seek(0);
  video.play().catch(error => {
    if (error.name !== 'AbortError') feedback('Press play to start');
  });
}

function playPause() {
  feedback('', video.paused ? 'play' : 'pause');
  if (video.paused) play();
  else video.pause();
}
$('#play').onclick = playPause;
video.onclick = event => {
  const touch = event.pointerType === 'touch' || matchMedia('(pointer:coarse)').matches;
  if (player.classList.contains('idle') && touch) showControls();
  else playPause();
};
video.ondblclick = () => toggleFull();
video.addEventListener('play', () => {
  ending.hidden = true;
  clearInterval(countdown);
  control('#play','pause','Pause (k)');
  showControls();
});
video.addEventListener('playing', () => watchHistory.record(info.id));
video.addEventListener('pause', () => {
  control('#play','play','Play (k)');
  showControls();
  savePosition();
});
video.addEventListener('waiting', () => {
  clearTimeout(spinnerTimeout);
  spinnerTimeout = setTimeout(() => { if (!video.paused) $('#buffering').hidden = false; }, 350);
});
for (const name of ['playing','pause','seeked','error']) {
  video.addEventListener(name, () => {
    clearTimeout(spinnerTimeout);
    $('#buffering').hidden = true;
  });
}
video.addEventListener('error', () => {
  ending.replaceChildren('Unable to play this video in this browser.',
    button('Retry', () => { ending.hidden = true; video.load(); play(); }, 'pill white'));
  ending.hidden = false;
});
window.addEventListener('pagehide', savePosition);

const replays = trackReplays(video, {
  id:info.id, storage, storagePrefix, watchHistory,
  draw(path, peak, label) {
    timeline.classList.toggle('has-activity', Boolean(path));
    timeline.classList.toggle('has-replays', Boolean(peak));
    $('#heatmap path').setAttribute('d', path);
    if (!preview.hidden) $('#replay-count').textContent = label(preview.time);
    updateSeekText(label(video.currentTime));
  }
});

function updateSeekText(plays) {
  const time = clock(video.currentTime) + ' of ' + clock(Math.round(duration()));
  timeline.setAttribute('aria-valuetext', time + (plays ? ', ' + plays : ''));
}

function buildTimeline() {
  const length = duration();
  const boundaries = [0,...chapters.map(c => c.start_time).filter(t => t > 0 && t < length),length];
  const segments = $('#segments');
  segments.replaceChildren();
  boundaries.slice(1).forEach((end,index) => {
    const part = el('i');
    part.start = boundaries[index];
    part.length = end - part.start;
    part.style.width = 100 * part.length / (length || 1) + '%';
    segments.append(part);
  });
  timeline.setAttribute('aria-valuemax', length);
  updateProgress();
}

function updateProgress() {
  const time = video.currentTime;
  const length = duration();
  const fraction = time / (length || 1);
  $('#track').style.setProperty('--progress', 100 * fraction + '%');
  let buffered = time;
  for (let i = 0; i < video.buffered.length; i++) {
    if (video.buffered.start(i) <= time + .1) buffered = Math.max(buffered, video.buffered.end(i));
  }
  for (const part of $('#segments').children) {
    const percent = value => 100 * clamp((value - part.start) / (part.length || 1), 0, 1) + '%';
    part.style.setProperty('--played', percent(time));
    part.style.setProperty('--loaded', percent(buffered));
  }
  const total = clock(Math.round(length));
  const current = remaining ? '−' + clock(Math.ceil(length - time)) : video.ended ? total : clock(time + .002);
  $('#time').textContent = current + ' / ' + total;
  timeline.setAttribute('aria-valuenow', Math.floor(time));
  updateSeekText(replays.label(time));
  const chapter = chapters[chapterAt(time)];
  $('#chapter').hidden = !chapter;
  if (chapter) $('#chapter span').textContent = chapter.title;
  if (panelType) {
    const rows = Array.from($('.panel-content').children);
    const active = rows.findLast(row => row.time <= time + .002);
    const old = $('.panel-content .active');
    if (old !== active) {
      old?.classList.remove('active');
      active?.classList.add('active');
    }
  }
}

$('#time').onclick = () => {
  remaining = !remaining;
  $('#time').dataset.tip = remaining ? 'Show elapsed time' : 'Show remaining time';
  updateProgress();
};
video.addEventListener('durationchange', buildTimeline);
video.addEventListener('progress', updateProgress);
video.addEventListener('timeupdate', () => {
  updateProgress();
  if (Math.abs(video.currentTime - lastSave) > 4 && !dragging) {
    savePosition();
    lastSave = video.currentTime;
  }
});
export function updateChapters() {
  chapters = info.chapters.filter(c => Number.isFinite(c.start_time));
  buildTimeline();
}
updateChapters();

function tile(node,time) {
  node.hidden = !info.previews;
  if (node.hidden) return;
  const interval = Math.max(5, Math.ceil(info.duration / 720));
  const index = Math.max(0, Math.floor(Math.min(time, duration() - .1) / interval));
  const rows = Math.floor(info.duration / (10 * interval)) + 1;
  node.style.backgroundImage = 'url("' + info.previews + '")';
  node.style.backgroundPosition = (index % 10) * 100 / 9 + '% ' + Math.floor(index / 10) * 100 / Math.max(1,rows - 1) + '%';
}

function scrub(event) {
  const box = timeline.getBoundingClientRect();
  const offset = clamp(event.clientX - box.left,0,box.width);
  const time = duration() * offset / box.width;
  if (dragging) seek(time);
  preview.hidden = false;
  preview.time = time;
  preview.style.left = clamp(offset, 84, box.width - 84) + 'px';
  $('#preview strong').textContent = chapters[chapterAt(time)]?.title || '';
  $('#preview span').textContent = clock(time);
  $('#replay-count').textContent = replays.label(time);
  tile($('#preview .tile'),time);
}
timeline.onpointerdown = event => {
  if (event.button !== 0) return;
  timeline.setPointerCapture(event.pointerId);
  resume = !video.paused;
  dragging = true;
  video.pause();
  timeline.classList.add('seeking');
  scrub(event);
};
timeline.onpointermove = scrub;
timeline.onpointerleave = () => { if (!dragging) preview.hidden = true; };
timeline.onlostpointercapture = () => {
  dragging = false;
  timeline.classList.remove('seeking');
  preview.hidden = true;
  player.focus({preventScroll:true});
  if (resume) play();
};

function chapterJump(direction) {
  const target = chapters[chapterAt(video.currentTime) + direction];
  seek(target?.start_time ?? (direction < 0 ? 0 : duration()));
  feedback(target?.title || clock(video.currentTime));
}

function hidePanel() {
  $('#panel').hidden = true;
  panelType = null;
}
export function openPanel(type) {
  if (panelType === type) return hidePanel();
  const transcriptMode = type === 'Transcript';
  const entries = transcriptMode ? transcript() : chapters;
  const list = $('.panel-content');
  list.replaceChildren();
  for (const entry of entries) {
    const time = entry.start_time;
    const label = entry.title || entry.text;
    const stamp = el('time','',clock(time));
    const row = button(label, () => {
      seek(time);
      if (player.contains(list)) hidePanel();
    });
    if (transcriptMode) row.replaceChildren(stamp, label);
    else {
      const image = el('span','tile');
      tile(image,time);
      row.replaceChildren(image,el('span','',label,el('br'),stamp));
    }
    row.time = time;
    list.append(row);
  }
  if (!entries.length) list.append(el('p','menu-item','No ' + type.toLowerCase() + ' available.'));
  panelType = type;
  $('#panel h2').textContent = type;
  $('#panel').hidden = false;
  updateProgress();
  const active = list.querySelector('.active');
  list.scrollTop = active ? active.offsetTop - 60 : 0;
  if (!player.contains(list)) $('#panel').scrollIntoView({behavior:'smooth',block:'nearest'});
}
$('#chapter').onclick = () => openPanel('Chapters');
$('#panel .circle').onclick = hidePanel;
$('#transcript').hidden = !data.tracks.length;
$('#transcript').onclick = () => openPanel('Transcript');

function setTheater(on) {
  document.body.classList.toggle('theater',on);
  syncSidebar();
  control('#theater',on ? 'normal' : 'theater',on ? 'Default view (t)' : 'Theater mode (t)');
}
function toggleTheater() {
  if (isFull()) return;
  if (document.body.classList.contains('mini')) toggleMini();
  setTheater(!document.body.classList.contains('theater'));
  window.scrollTo(0,0);
}
const mini = setupMiniplayer(active => {
  closeSettings();
  setTheater(false);
  document.body.classList.toggle('mini', active);
  control('#mini',active ? 'exit' : 'mini',active ? 'Expand (i)' : 'Miniplayer (i)');
  if (!active) window.scrollTo(0,0);
});
function toggleMini() {
  if (!isFull()) mini.toggle();
}
const isFull = () => document.fullscreenElement === player || player.classList.contains('expanded');
function fullChanged() {
  const active = isFull();
  control('#full',active ? 'exit' : 'full',active ? 'Exit full screen (f)' : 'Full screen (f)');
  const container = active ? player : $('#related');
  container.prepend($('#panel'));
  if (!active) hidePanel();
}
async function toggleFull() {
  if (document.body.classList.contains('mini')) toggleMini();
  if (document.fullscreenElement) await document.exitFullscreen();
  else if (!player.classList.contains('expanded') && player.requestFullscreen) {
    try { await player.requestFullscreen(); }
    catch { player.classList.add('expanded'); }
  } else player.classList.toggle('expanded');
  fullChanged();
}
document.addEventListener('fullscreenchange', fullChanged);
$('#full').onclick = toggleFull;
$('#theater').onclick = toggleTheater;
$('#mini').onclick = toggleMini;

const pip = $('#pip');
const nativePip = document.pictureInPictureEnabled && video.requestPictureInPicture;
const inPip = () => document.pictureInPictureElement === video || video.webkitPresentationMode === 'picture-in-picture';
function updatePip() {
  pip.hidden = !nativePip && !video.webkitSupportsPresentationMode?.('picture-in-picture');
  pip.ariaPressed = String(inPip());
  control('#pip', inPip() ? 'pip-exit' : 'pip', inPip() ? 'Exit picture in picture' : 'Picture in picture');
}
for (const name of ['loadedmetadata', 'enterpictureinpicture', 'leavepictureinpicture', 'webkitpresentationmodechanged']) {
  video.addEventListener(name, updatePip);
}
updatePip();
pip.onclick = async () => {
  try {
    if (!nativePip) video.webkitSetPresentationMode(inPip() ? 'inline' : 'picture-in-picture');
    else if (inPip()) await document.exitPictureInPicture();
    else await video.requestPictureInPicture();
  } catch {
    feedback('Picture in picture unavailable');
  }
};

const auto = $('#autoplay');
const modes = [...auto.querySelectorAll('button')];
const modeKey = data.playlist ? 'playlistPlaybackMode' : 'playbackMode';
let playbackMode = storage.get(modeKey, data.playlist || storage.get('autoplay', false) ? 'autoplay' : 'off');
if (!modes.some(item => item.dataset.mode === playbackMode)) playbackMode = 'off';
export const segment = setupLoop(seek, play, feedback, () => {
  updatePlaybackMode();
  if (data.clip && (segment.range?.start !== data.clip.start_ms / 1000 ||
      segment.range?.end !== Math.min(video.duration, data.clip.end_ms / 1000))) {
    $('#playing-clip').hidden = true;
    data.clip = null;
    mini.changeWatchUrl(info.url);
  }
});

function updatePlaybackMode() {
  video.loop = !segment.range && playbackMode === 'loop';
  auto.dataset.mode = playbackMode;
  for (const item of modes) item.ariaPressed = String(item.dataset.mode === playbackMode);
}
export function setPlaybackMode(mode) {
  segment.clear();
  const ended = video.ended;
  playbackMode = mode;
  storage.set(modeKey, mode);
  updatePlaybackMode();
  if (ended) onEnd();
}
for (const item of modes) item.onclick = () => setPlaybackMode(item.dataset.mode);
updatePlaybackMode();

export function setNext(item) {
  next = item;
  $('#next').disabled = !next;
  $('#next').title = next?.title || '';
}
export function goTo(item, url) {
  if (!item) return;
  savePosition();
  mini.next(item.id);
  try { sessionStorage.setItem(storagePrefix + 'previousVideo', info.url); }
  catch { /* Navigation also works without browser storage. */ }
  location.assign(scoredLink(item, (url || item.url) + '&play=1'));
}
function previousVideo() {
  const prev = sessionStorage.getItem(storagePrefix + 'previousVideo');
  if (data.playlist) return goTo(data.playlist.items[data.playlist.index - 1]);
  if (/^\/watch\?v=(?:[\w-]{11}|nv(?::|%3A)(?:[a-z]{2})?\d{1,18})$/.test(prev)) goTo({url:prev});
}
$('#next').onclick = () => goTo(next);
function onEnd() {
  savePosition();
  clearInterval(countdown);
  if ((video.loop || segment.range) && !sleepTimer.expired) {
    seek(segment.range?.start ?? 0);
    play();
    return;
  }
  showControls();
  control('#play','replay','Replay (k)');
  const replay = button('Replay',play,'pill',icon('replay'),'Replay');
  ending.hidden = false;
  if (sleepTimer.expired || !next || playbackMode !== 'autoplay') {
    ending.replaceChildren(replay);
    return;
  }
  const target = next;
  let seconds = 5;
  const notice = el('div');
  const tick = () => {
    notice.textContent = (target.local ? 'Up next' : 'Downloading next video') + ' in ' + seconds + '…';
    if (seconds-- <= 0) {
      clearInterval(countdown);
      goTo(target);
    }
  };
  const cancel = button('Cancel', () => {
    clearInterval(countdown);
    ending.replaceChildren(replay);
  }, 'pill');
  ending.replaceChildren(notice, el('strong','', target.title),
    el('div','',cancel,button('Play now',() => goTo(target),'pill white')));
  tick();
  countdown = setInterval(tick,1000);
}
video.addEventListener('ended', onEnd);

function skip(seconds) {
  seek(video.currentTime + seconds);
  feedback((seconds > 0 ? '+' : '−') + Math.abs(seconds) + ' seconds');
}
function volumeBy(step) {
  setVolume(Number($('#volume').value) / 100 + step, false);
  feedback($('#volume').value + '%','volume');
}
let hold, savedRate;
function startHold() {
  if (video.paused) return;
  hold = setTimeout(() => {
    savedRate = video.playbackRate;
    setSpeed(2);
    feedback('2×');
  }, 450);
}
function endHold() {
  clearTimeout(hold);
  hold = null;
  const active = savedRate !== undefined;
  if (active) {
    setSpeed(savedRate);
    savedRate = undefined;
  }
  return active;
}
window.addEventListener('blur', endHold);
document.addEventListener('keyup', event => {
  if (event.code !== 'Space' || !hold) return;
  if (!endHold()) playPause();
});
const useBookmark = setupBookmarks(seek, feedback);
document.addEventListener('keydown', event => {
  const key = event.key.toLowerCase();
  const target = event.target;
  if (event.defaultPrevented || event.isComposing || $('dialog[open]') ||
      target.isContentEditable || target.matches('textarea,input:not([type=range])')) return;
  if (!info.local && !['/', '?', 'n', 'p', 'medianexttrack', 'mediaprevioustrack'].includes(key)) return;
  // Shift changes the character (e.g. 1 to !), but the physical digit stays the same.
  const digit = event.shiftKey && /^(?:Digit|Numpad)?(\d)$/.exec(event.code || key);
  if (digit && !event.altKey && !event.metaKey) {
    if (!event.repeat) useBookmark(Number(digit[1]), event.ctrlKey);
  } else if ((event.ctrlKey || event.altKey) && ['arrowleft','arrowright'].includes(key)) {
    if (!chapters.length) return;
    chapterJump(key === 'arrowright' ? 1 : -1);
  } else if (event.ctrlKey || event.metaKey || event.altKey) return;
  else if (target.matches('input[type=range]') && (key.startsWith('arrow') || ['home','end'].includes(key))) return;
  else if (event.repeat && !['arrowup','arrowdown','arrowright','arrowleft','j','l',',','.'].includes(key)) {
    if (key === ' ') event.preventDefault();
    return;
  } else if (/^[0-9]$/.test(key)) seek(duration() * Number(key) / 10);
  else switch (key) {
    case ' ':
      if (target.closest('button,a,summary')) return;
      if (video.paused) playPause();
      else startHold();
      break;
    case 'mediaplaypause': case 'k': playPause(); break;
    case 'mediastop': video.pause(); seek(0); break;
    case 'arrowleft': skip(-5); break;
    case 'arrowright': skip(5); break;
    case 'j': skip(-10); break;
    case '[': case ']': case '\\': segment.mark(key); break;
    case 'l': skip(10); break;
    case 'arrowup': volumeBy(.05); break;
    case 'arrowdown': volumeBy(-.05); break;
    case 'm': toggleMute(); feedback($('#volume').value + '%',Number($('#volume').value) ? 'volume' : 'mute'); break;
    case 'c': toggleCaptions(); break;
    case 'd':
      if (!scrollToggle) return;
      scrollToggle.click();
      break;
    case 'home': seek(0); break;
    case 'end': seek(duration()); break;
    case ',': case '.':
      if (video.paused) seek(video.currentTime + (key === '.' ? 1 : -1) / (info.fps || 30));
      break;
    case '<': case '>':
      setSpeed(video.playbackRate + (key === '>' ? .25 : -.25));
      feedback(video.playbackRate + '×');
      break;
    case '+': case '=': case '-': case 'w': case 'o': captionStyle(key); break;
    case 'f': toggleFull(); break;
    case 't': toggleTheater(); break;
    case 'i': toggleMini(); break;
    case 'escape':
      if (!$('#settings-menu').hidden) closeSettings();
      else if (panelType) hidePanel();
      else if (isFull()) toggleFull();
      else if (document.body.classList.contains('mini')) toggleMini();
      else setTheater(false);
      break;
    case '/': if (isFull()) toggleFull(); search(); break;
    case '?': if (isFull()) toggleFull(); shortcuts(); break;
    case 'medianexttrack': case 'n':
      if (event.shiftKey || key === 'medianexttrack') goTo(next);
      break;
    case 'mediaprevioustrack': case 'p':
      if (event.shiftKey || key === 'mediaprevioustrack') previousVideo();
      break;
    default: return;
  }
  event.preventDefault();
  showControls();
});

if (navigator.mediaSession) {
  const handlers = {
    play, pause:() => video.pause(), stop:() => { video.pause(); seek(0); },
    nexttrack:() => goTo(next), previoustrack:previousVideo,
    seekto:event => seek(event.seekTime), seekbackward:() => skip(-10), seekforward:() => skip(10)
  };
  for (const [event, handle] of Object.entries(handlers)) {
    try { navigator.mediaSession.setActionHandler(event, handle); } catch { /* Optional media keys. */ }
  }
}

const params = new URLSearchParams(location.search);
function start() {
  setupSponsorBlock(seek);
  if (data.clip) {
    const start = data.clip.start_ms / 1000;
    const end = Math.min(video.duration, data.clip.end_ms / 1000);
    if (segment.set(start, end)) {
      $('#playing-clip span').textContent = timestamp(start) + ' – ' + timestamp(end);
      play();
    } else feedback('Clip unavailable');
    return;
  }
  const time = pendingSeek ?? (params.has('t') ? parseFloat(params.get('t')) : storage.get(positionKey, 0));
  if (time > 0 && time < duration()) seek(time);
  if (params.has('play')) play();
}
if (video.readyState >= 1) start();
else video.addEventListener('loadedmetadata', start, {once:true});
