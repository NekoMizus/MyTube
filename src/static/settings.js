import { $, data, info, el, icon, button, menuItem, storage, storagePrefix, clamp, clock } from './ui.js';
import { language, currentTrack, currentAudio, changeAudio, changeCaptions, stableVolume } from './tracks.js';
import { createSleepTimer, maxMinutes } from './sleep-timer.js';
import { rangeEditor, timestamp } from './range-editor.js';
import { createSegmentLoop } from './segments.js';
import { toggleStats } from './stats.js';
import { createSponsorBlock } from './sponsorblock.js';

const video = $('#video');
const menu = $('#settings-menu');
const gear = $('#settings');
const glow = $('#glow');
let bookmarkSection;
let sleepSection;
let loopSection;
let sponsorBlock;
let quality = -1;
let source = 0;

const speedName = rate => rate === 1 ? 'Normal' : +rate.toFixed(2) + '×';
const trackName = t => language(t.lang) + (t.dub ? ' (dub)' : t.lang.endsWith('-orig') ? ' (original)' : '');
const qualityName = item => item.height ? item.height + 'p' + (info.fps >= 50 ? Math.round(info.fps) : '') : 'Original';
const activeQuality = () => quality === -1 ? 'Auto (' + qualityName(data.sources[source]) + ')' : qualityName(data.sources[quality]);

export function setSpeed(rate) {
  video.defaultPlaybackRate = video.playbackRate = clamp(+rate.toFixed(2), .25, 2);
}

function setQuality(index) {
  quality = index;
  const target = Math.max(0, index);
  if (target === source) return;
  source = target;
  const time = video.currentTime;
  const playing = !video.paused;
  video.src = data.sources[source].url;
  video.currentTime = time;
  if (playing) video.play().catch(() => {});
}

const canvas = glow.getContext('2d');
const poster = new Image();
function paintGlow() {
  if (glow.hidden) return;
  const image = !video.currentTime && video.paused && poster.naturalWidth ? poster : video;
  if (image === video && video.readyState < 2) return;
  canvas.drawImage(image, 0, 0, glow.width, glow.height);
}
glow.hidden = !storage.get('ambient', true);
poster.onload = paintGlow;
export function updatePoster() {
  if (info.poster) {
    if (video.getAttribute('poster') !== info.poster) video.poster = info.poster;
    poster.src = info.poster;
  }
}
updatePoster();
video.addEventListener('timeupdate', paintGlow);
video.addEventListener('loadeddata', paintGlow);

export function closeSettings() {
  menu.hidden = true;
  gear.setAttribute('aria-expanded', 'false');
}

function toggle(image, label, checked, action) {
  const item = menuItem(image, label, () => {
    action(!checked);
    settings();
  });
  item.setAttribute('role', 'switch');
  item.setAttribute('aria-checked', checked);
  item.append(el('span','switch'));
  return item;
}

function section(image, label, value, click) {
  const item = menuItem(image, label, click);
  item.append(el('span','menu-value',value),icon('chevron','arrow'));
  return item;
}

function menuHeader(label, onBack = settings) {
  const back = menuItem('back', label, onBack);
  back.classList.add('menu-head');
  menu.replaceChildren(back);
  menu.scrollTop = 0;
  return back;
}

function submenu(label, choices, current, select, extra) {
  menuHeader(label);
  if (extra) menu.append(extra);
  for (const [id, name] of choices) {
    const choice = button(name, () => {
      select(id);
      closeSettings();
    }, 'menu-item', id === current ? icon('check') : el('span','icon'), name);
    choice.setAttribute('role','menuitemradio');
    choice.setAttribute('aria-checked', id === current);
    menu.append(choice);
  }
}

function speedMenu() {
  const input = el('input');
  input.type = 'range';
  input.id = 'custom-speed';
  input.min = .25;
  input.max = 2;
  input.step = .05;
  input.value = video.playbackRate;
  const value = el('span','',speedName(video.playbackRate));
  input.oninput = () => {
    setSpeed(Number(input.value));
    value.textContent = speedName(video.playbackRate);
    menu.querySelectorAll('[role=menuitemradio]').forEach(row => {
      const match = row.ariaLabel === value.textContent;
      row.setAttribute('aria-checked', match);
      row.firstChild.replaceWith(match ? icon('check') : el('span','icon'));
    });
  };
  const presets = [.25,.5,.75,1,1.25,1.5,1.75,2].map(rate => [rate, speedName(rate)]);
  submenu('Playback speed', presets, video.playbackRate, setSpeed, el('label','custom-speed','Custom  ', value, input));
}

export function setupSleepTimer(feedback) {
  const value = el('span');
  const countdown = el('span','menu-value');
  const off = menuItem('close','Turn off', () => set(0));
  const input = el('input');
  input.type = 'number';
  input.inputMode = 'numeric';
  input.required = true;
  input.min = 1;
  input.max = maxMinutes;
  const form = el('form','sleep-custom', el('label','','Custom minutes',input), el('button','pill white','Set'));
  form.onsubmit = event => {
    event.preventDefault();
    set(input.valueAsNumber);
  };
  const presets = el('div','sleep-presets');
  for (const minutes of [5, 10, 15, 30, 45, 60]) {
    presets.append(button(minutes + ' minutes', () => set(minutes), 'pill', minutes + ' min'));
  }

  function set(minutes) {
    const target = menu.querySelector(':focus-visible') ? gear : $('#player');
    timer.setMinutes(minutes);
    closeSettings();
    target.focus({preventScroll:true});
    feedback(minutes ? 'Sleep timer · ' + clock(minutes * 60) : 'Sleep timer off', 'moon');
  }

  sleepSection = section('moon','Sleep timer',value, () => {
    const back = menuHeader('Sleep timer', () => {
      settings();
      sleepSection.focus();
    });
    back.append(countdown);
    back.ariaLabel = 'Sleep timer, back to settings';
    input.value = '';
    menu.append(off, presets, form);
    back.focus({preventScroll:true});
  });
  const timer = createSleepTimer(video, {
    key:storagePrefix + 'sleepTimer',
    update(seconds) {
      const text = seconds ? clock(seconds) + ' left' : 'Off';
      value.textContent = countdown.textContent = text;
      sleepSection.setAttribute('aria-description', text);
      off.hidden = !seconds;
    },
    onExpire:() => feedback('Sleep timer ended', 'moon')
  });
  return timer;
}

export function setupLoop(seek, play, feedback, updateMode) {
  const value = el('span','','Off');
  const marker = $('#loop-range');
  const stop = $('#stop-loop');
  let pending;
  const loop = createSegmentLoop(video, seek, range => {
    pending = undefined;
    updateMode();
    marker.hidden = stop.hidden = !range;
    value.textContent = range ? 'On' : 'Off';
    if (!range) return;
    marker.style.left = 100 * range.start / video.duration + '%';
    marker.style.width = 100 * (range.end - range.start) / video.duration + '%';
    stop.querySelector('span').textContent = timestamp(range.start) + ' – ' + timestamp(range.end);
  });
  function clear() {
    pending = undefined;
    loop.clear();
    value.textContent = 'Off';
    stop.hidden = true;
  }
  stop.onclick = clear;
  loopSection = section('ab','A–B loop',value, () => {
    const back = menuHeader('A–B loop');
    const start = pending ?? video.currentTime;
    const editor = rangeEditor(video, loop.range || {start, end:Math.min(video.duration, start + 10)});
    const cancel = button('Clear loop', () => {
      clear();
      closeSettings();
    }, 'pill');
    cancel.type = 'button';
    const actions = el('div','range-actions',cancel,el('button','pill white','Loop section'));
    const form = el('form','loop-form',editor.fields,actions);
    form.onsubmit = event => {
      event.preventDefault();
      const range = editor.read();
      if (!range || !loop.set(range.start, range.end)) return;
      closeSettings();
      play();
    };
    menu.append(form);
    back.focus({preventScroll:true});
  });
  function mark(key) {
    if (key === '[') {
      clear();
      pending = video.currentTime;
      value.textContent = 'A · ' + timestamp(pending);
      stop.querySelector('span').textContent = value.textContent + ' · Set B with ]';
      stop.hidden = false;
    } else if (key === ']') {
      if (pending === undefined) return feedback('Set the start with [');
      if (!loop.set(pending, video.currentTime)) return feedback('Choose an end after the start');
      play();
    } else clear();
  }
  return {get range() { return loop.range; }, set:loop.set, clear, mark};
}

function bookmarkRow(time, slot, useBookmark) {
  const stamp = time === null ? 'Add bookmark' : clock(time);
  const label = time === null ? 'Add bookmark ' + slot : 'Jump to bookmark ' + slot + ' at ' + stamp;
  const action = button(label, () => useBookmark(slot), 'menu-item',
    el('kbd','', 'Shift + ' + slot), stamp, icon(time === null ? 'plus' : 'play'));
  const row = el('div','bookmark-row',action);
  if (time !== null) {
    const remove = button('Delete bookmark ' + slot, () => useBookmark(slot, true), 'circle', icon('trash'));
    remove.title = 'Delete bookmark (Ctrl + Shift + ' + slot + ')';
    row.append(remove);
  }
  return row;
}

export function setupBookmarks(seek, feedback) {
  const key = 'bookmarks:' + info.id;
  const saved = storage.get(key, []);
  const bookmarks = Array.from({length:10}, (_, slot) =>
    Number.isFinite(saved[slot]) && saved[slot] >= 0 ? saved[slot] : null);
  const count = el('span');
  const rows = el('div');

  function updateCount() {
    count.textContent = bookmarks.filter(Number.isFinite).length + ' / ' + bookmarks.length;
  }

  function useBookmark(slot, remove = false) {
    const time = bookmarks[slot];
    const name = 'Bookmark ' + slot;
    if (remove && time === null) {
      feedback(name + ' is empty');
      return;
    }
    if (!remove && time !== null) {
      closeSettings();
      seek(time);
      feedback(name + ' · ' + clock(time), 'bookmark');
      return;
    }
    bookmarks[slot] = remove ? null : video.currentTime;
    storage.set(key, bookmarks);
    updateCount();
    if (!menu.hidden && menu.contains(rows)) {
      const row = rows.children[slot];
      const focused = row.contains(document.activeElement);
      const replacement = bookmarkRow(bookmarks[slot], slot, useBookmark);
      row.replaceWith(replacement);
      if (focused) replacement.firstChild.focus({preventScroll:true});
    } else {
      feedback(name + (remove ? ' deleted' : ' saved at ' + clock(bookmarks[slot])), 'bookmark');
    }
  }

  updateCount();
  bookmarkSection = section('bookmark', 'Bookmarks', count, () => {
    menuHeader('Bookmarks');
    rows.replaceChildren(...bookmarks.map((time, slot) => bookmarkRow(time, slot, useBookmark)));
    menu.append(rows);
  });
  return useBookmark;
}

export function setupSponsorBlock(seek) {
  const button = $('#skip-sponsor');
  if (!button) return;
  const ticks = $('#sponsor-ticks');
  sponsorBlock = createSponsorBlock(video, button, seek, storage, positions => {
    ticks.replaceChildren(...positions.map(percent => {
      const tick = el('i');
      tick.style.left = percent + '%';
      return tick;
    }));
  });
}

function settings() {
  const subtitles = [[-1,'Off'], ...data.tracks.map((track,index) => [index,trackName(track)])];
  const audio = [[-1,(info.language ? language(info.language) + ' ' : '') + '(original)'],
    ...data.audio.map((track,index) => [index,trackName(track)])];
  const qualityOptions = data.sources.map((item,index) => [index, qualityName(item)]);
  qualityOptions.sort((a,b) => data.sources[b[0]].height - data.sources[a[0]].height);
  qualityOptions.push([-1,'Auto']);
  const note = data.tracks.length ? null : el('p','menu-item secondary','No subtitles available for this video.');
  menu.replaceChildren(
    toggle('ambient','Ambient mode',!glow.hidden, enabled => {
      storage.set('ambient',enabled);
      glow.hidden = !enabled;
      paintGlow();
    }),
    toggle('audio','Stable volume',storage.get('stable',false),stableVolume),
    sleepSection,
    loopSection,
    toggle('mini','Automatic miniplayer',storage.get('autoMini',false) === true, enabled => storage.set('autoMini',enabled)),
    ...(sponsorBlock ? [toggle('next','SponsorBlock',sponsorBlock.enabled,sponsorBlock.setEnabled)] : []),
    section('volume','Audio track',audio[currentAudio() + 1][1], () => submenu('Audio track', audio, currentAudio(), changeAudio)),
    section('cc','Subtitles/CC',subtitles[currentTrack() + 1][1], () => submenu('Subtitles/CC', subtitles, currentTrack(), changeCaptions, note)),
    bookmarkSection,
    section('speed','Playback speed',speedName(video.playbackRate),speedMenu),
    menuItem('chart', $('#nerd-stats').hidden ? 'Stats for nerds' : 'Hide stats for nerds', () => {
      closeSettings();
      toggleStats();
    }),
    section('quality','Quality',activeQuality(), () => submenu('Quality', qualityOptions, quality, setQuality))
  );
  gear.setAttribute('aria-expanded', 'true');
  menu.hidden = false;
  menu.scrollTop = 0;
}
gear.onclick = event => {
  if (!menu.hidden) return closeSettings();
  settings();
  if (!event.detail) menu.firstElementChild.focus({preventScroll:true});
};
menu.addEventListener('keydown', event => {
  if (event.key !== 'Escape') return;
  event.preventDefault();
  closeSettings();
  gear.focus({preventScroll:true});
});
document.addEventListener('pointerdown', event => {
  if (!menu.contains(event.target) && !gear.contains(event.target)) closeSettings();
});
