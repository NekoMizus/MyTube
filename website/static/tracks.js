import { $, data, info, el, storage, clamp } from './ui.js';

const video = $('#video');
const captions = $('#captions');
const media = [video];
let context, compressor, input;
let dubbed;
let selected = -1;
let previous = Math.max(0, data.tracks.findIndex(track => !track.dub));
let scale = 1;
const opacity = [1, .75, .5, .25];
let textIndex = 0, shadeIndex = 1;

export function language(code) {
  try {
    return new Intl.DisplayNames(['en'], {type:'language'}).of(code.replace(/-orig$/, ''));
  } catch { return code; }
}

function cueText(cue) {
  return cue.getCueAsHTML().textContent.trim();
}

function updateCaptions() {
  const track = video.textTracks[selected];
  const text = Array.from(track?.activeCues || [], cueText).filter(Boolean).join('\n');
  captions.replaceChildren();
  if (text) captions.append(el('span', '', text));
}

export function changeCaptions(index) {
  selected = index;
  if (index >= 0) previous = index;
  for (const [i, track] of Array.from(video.textTracks).entries()) {
    // Hidden mode loads cues for both our caption overlay and the transcript.
    track.mode = 'hidden';
    track.oncuechange = i === index ? updateCaptions : null;
  }
  updateCaptions();
  $('#cc').ariaPressed = String(index >= 0);
}

export function transcript() {
  const cues = video.textTracks[previous]?.cues || [];
  const rows = [];
  for (const cue of cues) {
    // Auto-generated WebVTT often repeats the previous line in each cue.
    const lines = cueText(cue).split('\n').map(line => line.trim());
    if (rows.length && lines[0] === rows.at(-1).text) lines.shift();
    const text = lines.join(' ').trim();
    if (text) rows.push({start_time:cue.startTime, text});
  }
  return rows;
}

export function captionStyle(key) {
  if (key === 'w') shadeIndex = (shadeIndex + 1) % 5;
  else if (key === 'o') textIndex = (textIndex + 1) % 4;
  else scale = clamp(scale + (key === '-' ? -.25 : .25), .5, 3);
  captions.style.setProperty('--scale', scale);
  captions.style.setProperty('--shade', opacity[shadeIndex] ?? 0);
  captions.style.setProperty('--opacity', opacity[textIndex]);
}

export function toggleCaptions() {
  if (data.tracks.length) changeCaptions(selected < 0 ? previous : -1);
}

export function setVolume(level, muted) {
  const fraction = clamp(level, 0, 1);
  storage.set('volume', fraction);
  storage.set('muted', muted);
  for (const item of media) {
    item.volume = fraction;
    item.muted = muted || Boolean(dubbed && item === video);
  }
  const percent = Math.round((muted ? 0 : fraction) * 100);
  $('#volume').value = percent;
  $('#volume').setAttribute('aria-valuetext', percent + '%');
  $('#volume-slider').dataset.tip = percent + '%';
  $('#volume').style.setProperty('--vol', percent + '%');
  $('#mute use').setAttribute('href', '/static/icons.svg#' + (!percent ? 'mute' : percent < 50 ? 'quiet' : 'volume'));
  $('#mute').ariaLabel = $('#mute').dataset.tip = percent ? 'Mute (m)' : 'Unmute (m)';
}

export function toggleMute() {
  setVolume(video.volume || 1, Boolean(Number($('#volume').value)));
}

export function stableVolume(enabled) {
  if (enabled && !context) {
    context = new AudioContext();
    input = context.createGain();
    compressor = context.createDynamicsCompressor();
    compressor.threshold.value = -22;
    compressor.ratio.value = 5;
    compressor.knee.value = 12;
    compressor.attack.value = .005;
    compressor.release.value = .35;
    for (const item of media) context.createMediaElementSource(item).connect(input);
    const gain = context.createGain();
    gain.gain.value = 1.6;
    compressor.connect(gain).connect(context.destination);
  }
  if (context) {
    context.resume();
    input.disconnect();
    input.connect(enabled ? compressor : context.destination);
  }
  storage.set('stable', enabled);
}

function syncDub() {
  if (!dubbed) return;
  dubbed.playbackRate = video.playbackRate;
  if (Math.abs(video.currentTime - dubbed.currentTime) > .15) dubbed.currentTime = video.currentTime;
  if (video.paused || video.seeking || video.readyState < 3) dubbed.pause();
  else if (dubbed.paused && !dubbed.ended) dubbed.play().catch(error => {
    if (error.name === 'NotAllowedError') video.pause();
  });
}

export function changeAudio(index) {
  if (dubbed) {
    dubbed.onloadedmetadata = null;
    dubbed.onerror = null;
    dubbed.pause();
    media.pop();
    dubbed = null;
  }
  if (index >= 0) {
    dubbed = new Audio(data.audio[index].url);
    dubbed.onloadedmetadata = syncDub;
    dubbed.onerror = () => changeAudio(-1);
    if (context) context.createMediaElementSource(dubbed).connect(input);
    media.push(dubbed);
    syncDub();
  }
  setVolume(video.volume, storage.get('muted', false));
}

export const currentTrack = () => selected;
export function volumeStats() {
  const output = dubbed || video;
  const volume = output.muted ? 0 : Math.round(output.volume * 100);
  const normalized = storage.get('stable', false) && compressor
    ? Math.round(volume * 1.6 * 10 ** (compressor.reduction / 20)) + '%' : 'Off';
  return volume + '% / ' + normalized;
}
export const currentAudio = () => data.audio.findIndex(track => track.url === dubbed?.getAttribute('src'));

changeCaptions(-1);
$('#cc').disabled = !data.tracks.length;
$('#cc').onclick = toggleCaptions;
$('#mute').onclick = toggleMute;
$('#volume').oninput = event => setVolume(event.target.value / 100, false);
setVolume(storage.get('volume', 1), storage.get('muted', false));
for (const name of ['playing','waiting','pause','seeking','seeked','timeupdate','ratechange']) {
  video.addEventListener(name, syncDub);
}
video.addEventListener('play', () => {
  if (storage.get('stable', false)) stableVolume(true);
});
