import { $, data, feedSettings, button, clamp, clock, compact, el, icon, menu, menuItem, modal,
  closeMenu, storage, storagePrefix, toast, watchHistory } from './ui.js';
import { addToPlaylist, setupRating, share, toggleSaved } from './browse.js';
import { channelUrl } from './directory.js';
import { directory } from './sidebar.js';
import { getShorts, setupSubscription } from './channel.js';
import { setupComments, prose } from './comments.js';
import { createSleepTimer, maxMinutes } from './sleep-timer.js';
import { downloadJob } from './jobs.js';
import { track } from './telemetry.js';

const feed = $('#short-feed');
const player = $('#short-player');
const video = $('#short-video');
const status = $('#short-status');
const seek = $('#short-seek');
const comments = $('#comments');
const previous = $('#previous-short');
const next = $('#next-short');
const items = data.videos;
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
let index = -1, request, page, loadDelay, commentsReady;
let speed = 1, timeLeft = 0, advance = false, timer;
const url = item => '/shorts/' + item.id;

function message(text, retry) {
  status.hidden = !text;
  status.replaceChildren(text);
  if (retry) status.append(button('Retry', retry, 'pill white'));
}

function control(id, label, name) {
  const node = $(id);
  node.title = node.ariaLabel = label;
  node.replaceChildren(icon(name));
}

function showVolume() {
  const off = video.muted || !video.volume;
  control('#short-mute', off ? 'Unmute (m)' : 'Mute (m)', off ? 'mute' : 'volume');
}

function mute() {
  if (!video.volume) {
    video.volume = 1;
    video.muted = false;
  }
  else video.muted = !video.muted;
  storage.set('muted', video.muted);
  storage.set('volume', video.volume);
  showVolume();
}

async function play() {
  if (!video.hasAttribute('src')) return;
  try {
    await video.play();
  } catch (error) {
    if (error.name !== 'NotAllowedError') return;
    if (!video.muted) {
      video.muted = true;
      showVolume();
      return play();
    }
    message('Tap to play');
  }
}

function togglePlay() {
  if (video.paused) play();
  else video.pause();
}

function showProgress() {
  const total = Number.isFinite(video.duration) ? video.duration : 0;
  seek.max = total || 1;
  seek.value = video.currentTime;
  seek.disabled = !total;
  seek.style.setProperty('--played', 100 * video.currentTime / (total || 1) + '%');
  seek.setAttribute('aria-valuetext', clock(video.currentTime) + ' of ' + clock(total));
}

function showSaved() {
  const saved = storage.get('saved', []).includes(items[index].id);
  $('#short-save').ariaPressed = String(saved);
  $('#short-save span').textContent = saved ? 'Saved' : 'Save';
  $('#short-save').ariaLabel = saved ? 'Remove from Watch later' : 'Save to Watch later';
}

function showDetails(item) {
  document.title = item.title + ' - Shorts - MyTube';
  video.ariaLabel = $('#short-title').textContent = item.title;
  const creator = $('#short-channel');
  creator.replaceChildren(directory.avatar(item), el('strong', '', item.uploader_id || item.channel));
  if (item.channel_is_verified) creator.append(icon('verified'));
  if (item.unknown_channel) creator.removeAttribute('href');
  else creator.href = channelUrl(item);
  setupSubscription(item);
  setupRating(item);
  showSaved();
  if (comments) {
    const local = storage.get('posts:' + item.id, []).length;
    $('#open-comments span').textContent = compact((item.comment_count ?? page?.comments.length ?? 0) + local);
    $('#open-comments').disabled = !page;
    $('#sort').disabled = !page;
  }
}

function showComments(open) {
  if (!comments) return;
  comments.hidden = !open;
  $('#open-comments').ariaExpanded = String(open);
  if (!open || !page || commentsReady) return;
  setupComments(page, time => { video.currentTime = time; }, rows => {
    const extra = rows.length - page.comments.length;
    $('#open-comments span').textContent = compact((page.video.comment_count ?? page.comments.length) + extra);
  });
  comments.scrollTop = 0;
  commentsReady = true;
}

async function load(item, signal) {
  async function metadata() {
    const response = await fetch(item.url + '&short=1', {
      mode:'same-origin', redirect:'error', headers:{Accept:'application/json'}, signal
    });
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (String(result.user) !== document.body.dataset.user || result.video.id !== item.id) throw new Error();
    return result;
  }
  try {
    let result = await metadata();
    if (!result.video.local && !signal.aborted && $('#create')) {
      message('Downloading Short…');
      const response = await downloadJob('/watch/download/' + item.id, null, null, signal);
      if (response.status === 429) {
        const {error} = await response.json();
        if (!signal.aborted) message(error, () => select(index));
        return;
      }
      if (!response.ok || signal.aborted) throw new Error();
      result = await metadata();
    }
    if (signal.aborted) return;
    if (!result.sources.length) throw new Error();
    page = result;
    Object.assign(item, result.video);
    showDetails(item);
    if (comments && !comments.hidden) showComments(true);
    track(video, result, feedSettings, storage, signal);
    for (const caption of result.tracks) {
      const text = el('track');
      text.kind = 'subtitles';
      text.srclang = text.label = caption.lang;
      text.src = caption.url;
      video.append(text);
    }
    video.src = result.sources[0].url;
    video.playbackRate = speed;
    play();
  } catch {
    if (!signal.aborted) message('Couldn’t open this Short.', () => select(index));
  }
}

// Use one media element. Delay the download while swiping past remote posters.
function select(position) {
  const first = index < 0;
  clearTimeout(loadDelay);
  closeMenu();
  video.pause();
  request?.abort();
  request = new AbortController();
  video.removeAttribute('src');
  video.replaceChildren();
  video.load();
  page = null;
  commentsReady = false;
  if (comments) {
    $('#composer').replaceChildren();
    $('#threads').replaceChildren();
    $('#comment-count').textContent = 'Loading…';
  }
  index = position;
  const item = items[index];
  const path = url(item) + (first && new URLSearchParams(location.search).has('from_search') ? '?from_search=1' : '');
  history.replaceState(null, '', path);
  feed.children[index].append(player);
  for (const offset of [-1, 1]) {
    const slide = feed.children[index + offset];
    const poster = items[index + offset]?.thumbnail;
    if (slide && poster && !slide.firstChild.childElementCount) {
      const image = el('img');
      image.alt = '';
      image.src = poster;
      slide.firstChild.append(image);
    }
  }
  if (item.thumbnail) video.poster = item.thumbnail;
  else video.removeAttribute('poster');
  previous.disabled = !index;
  next.disabled = index === items.length - 1;
  video.loop = !advance || next.disabled;
  showProgress();
  showDetails(item);
  message('Loading…');
  loadDelay = setTimeout(() => load(item, request.signal), first || item.local ? 0 : 300);
}

function move(by) {
  const position = clamp(index + by, 0, items.length - 1);
  feed.scrollTo({top:position * feed.clientHeight, behavior:reducedMotion.matches ? 'instant' : 'smooth'});
}

function options(title, choices, selected, choose) {
  modal(title, ...choices.map(([value, label]) => menuItem(value === selected ? 'check' : '', label, () => {
    choose(value);
    $('#dialog').close();
  })));
}

function timerOptions() {
  const set = minutes => {
    timer.setMinutes(minutes);
    $('#dialog').close();
    toast(minutes ? 'Sleep timer · ' + clock(minutes * 60) : 'Sleep timer off');
  };
  const input = el('input');
  input.type = 'number';
  input.required = true;
  input.min = 1;
  input.max = maxMinutes;
  input.ariaLabel = input.placeholder = 'Minutes';
  const form = el('form', 'short-options', input, el('button', 'pill white', 'Set'));
  form.onsubmit = event => { event.preventDefault(); set(input.valueAsNumber); };
  const presets = [5, 10, 15, 30, 45, 60].map(n => button(n + ' min', () => set(n), 'pill'));
  if (timeLeft) presets.unshift(button('Turn off', () => set(0), 'pill'));
  modal('Sleep timer' + (timeLeft ? ' · ' + clock(timeLeft) + ' left' : ''), el('div', 'short-options', ...presets), form);
}

function showMore() {
  const item = items[index];
  const actions = [
    menuItem('play', 'Watch as video', item.url + '&play=1&t=' + Math.floor(video.currentTime)),
    menuItem('save', 'Save to playlist', () => addToPlaylist(item)),
    menuItem('next', (advance ? 'Turn off' : 'Turn on') + ' auto-scroll', () => {
      advance = !advance;
      video.loop = !advance || next.disabled;
    }),
    menuItem('speed', 'Playback speed · ' + speed + '×', () => options('Playback speed',
      [.25, .5, .75, 1, 1.25, 1.5, 1.75, 2].map(n => [n, n === 1 ? 'Normal' : n + '×']),
      speed, value => { speed = video.playbackRate = value; })),
    menuItem('moon', 'Sleep timer' + (timeLeft ? ' · ' + clock(timeLeft) : ''), timerOptions)
  ];
  const tracks = Array.from(video.textTracks);
  if (tracks.length) actions.push(menuItem('cc', 'Subtitles/CC', () => options('Subtitles/CC',
    [[-1, 'Off'], ...tracks.map((track, i) => [i, track.label])], tracks.findIndex(t => t.mode === 'showing'),
    selected => tracks.forEach((t, i) => { t.mode = i === selected ? 'showing' : 'disabled'; }))));
  menu($('#short-more'), ...actions);
}

function keydown(event) {
  if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey || event.altKey ||
      event.target.isContentEditable || event.target.matches('input,textarea,select') || $('dialog[open]')) return;
  switch (event.key.toLowerCase()) {
    case 'arrowup': case 'pageup': move(-1); break;
    case 'arrowdown': case 'pagedown': move(1); break;
    case ' ':
      if (event.target.closest('button,a')) return;
      togglePlay();
      break;
    case 'k': togglePlay(); break;
    case 'm': mute(); break;
    case 'f': $('#short-full').click(); break;
    case 'arrowright': video.currentTime += 5; break;
    case 'arrowleft': video.currentTime -= 5; break;
    case 'escape': showComments(false); break;
    default: return;
  }
  event.preventDefault();
}

function setupFeed() {
  const selected = items.findIndex(item => item.id === data.selected);
  if (selected > 0) items.push(...items.splice(0, selected));
  feed.replaceChildren();
  for (let i = 0; i < items.length; i++) {
    const slide = el('div', 'short-slide', el('div', 'short-poster'));
    if (!i) slide.append(player);
    feed.append(slide);
  }
  previous.onclick = () => move(-1);
  next.onclick = () => move(1);
  // A single mouse notch is usually too small to cross a full-height snap point.
  let distance = 0, wheelEnd;
  feed.addEventListener('wheel', event => {
    if (event.ctrlKey || Math.abs(event.deltaX) >= Math.abs(event.deltaY)) return;
    event.preventDefault();
    clearTimeout(wheelEnd);
    wheelEnd = setTimeout(() => { distance = 0; }, 160);
    if (Math.abs(distance) >= 30) return;
    distance += event.deltaY * (event.deltaMode ? 30 : 1);
    if (Math.abs(distance) >= 30) move(Math.sign(distance));
  }, {passive:false});
  feed.onscroll = () => {
    const position = clamp(Math.round(feed.scrollTop / feed.clientHeight), 0, items.length - 1);
    if (position !== index) select(position);
  };
  let height = feed.clientHeight;
  new ResizeObserver(() => {
    if (height === feed.clientHeight) return;
    height = feed.clientHeight;
    feed.scrollTop = index * height;
  }).observe(feed);
  document.addEventListener('keydown', keydown);
  timer = createSleepTimer(video, {
    key:storagePrefix + 'sleepTimer', update:seconds => { timeLeft = seconds; },
    onExpire:() => toast('Sleep timer ended')
  });
  video.volume = clamp(storage.get('volume', 1), 0, 1);
  video.muted = storage.get('muted', false);
  showVolume();
  video.onclick = $('#short-play').onclick = togglePlay;
  video.ondblclick = () => {
    if ($('#like').ariaPressed !== 'true') $('#like').click();
    toast('Liked');
  };
  $('#short-mute').onclick = mute;
  video.onplay = () => control('#short-play', 'Pause (k)', 'pause');
  video.onpause = () => control('#short-play', 'Play (k)', 'play');
  video.onplaying = () => {
    message('');
    watchHistory.record(items[index].id);
  };
  video.onended = () => { if (advance && !timer.expired) move(1); };
  video.onerror = () => {
    if (video.error) message('Unable to play this Short.', () => select(index));
  };
  seek.oninput = () => { video.currentTime = seek.valueAsNumber; showProgress(); };
  video.ontimeupdate = video.ondurationchange = showProgress;
  $('#short-save').onclick = () => { toggleSaved(storage.get('saved', []), items[index]); showSaved(); };
  $('#short-share').onclick = () => share({url:url(items[index])});
  $('#short-more').onclick = showMore;
  $('#short-title').onclick = () => {
    const item = items[index];
    const count = item.view_count == null ? '' : item.view_count.toLocaleString() + ' views';
    const description = prose(item.description || '', time => {
      video.currentTime = time;
      $('#dialog').close();
    });
    modal(item.title, el('div', 'secondary', count), el('div', 'prose short-description', description));
  };
  if (comments) {
    $('#open-comments').onclick = () => showComments(comments.hidden);
    $('#close-comments').onclick = () => showComments(false);
  }
  if (document.fullscreenEnabled) {
    $('#short-full').hidden = false;
    $('#short-full').onclick = async () => {
      try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await $('#shorts').requestFullscreen();
      } catch { toast('Full screen unavailable'); }
    };
    document.addEventListener('fullscreenchange', () => {
      const full = document.fullscreenElement;
      control('#short-full', full ? 'Exit full screen (f)' : 'Full screen (f)', full ? 'exit' : 'full');
      const parent = full || document.body;
      parent.append($('#popup'), $('#toast'));
    });
  }
  select(0);
}

if ($('#get-shorts')) $('#get-shorts').onclick = () => getShorts(items[index]);
if (feed) setupFeed();
