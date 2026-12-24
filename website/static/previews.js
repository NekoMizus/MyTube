import { clock, el, icon } from './ui.js';

let active;

function stop() {
  if (!active) return;
  const { timer, layer, video } = active;
  active = null;
  clearTimeout(timer);
  if (video) {
    video.pause();
    video.removeAttribute('src');
    video.load();
    layer.remove();
  }
}

function play(preview, item) {
  const { thumbnail } = preview;
  if (!thumbnail.isConnected || document.hidden) return stop();
  const video = el('video');
  video.muted = true;
  video.playsInline = true;
  video.disablePictureInPicture = true;
  const time = el('span', 'duration', clock(0));
  const progress = el('span', 'preview-progress');
  const layer = el('span', 'hover-preview', video, icon('mute'), time, progress);
  layer.ariaHidden = 'true';
  layer.hidden = true;
  Object.assign(preview, { video, layer });
  thumbnail.insertBefore(layer, thumbnail.querySelector('.score-badge'));

  function finish() {
    // An earlier play() can reject after the pointer has moved to another card.
    if (active === preview) stop();
  }
  video.onended = video.onerror = finish;
  video.ontimeupdate = () => {
    if (!thumbnail.isConnected) return finish();
    time.textContent = clock(video.currentTime);
    progress.style.width = 100 * video.currentTime / video.duration + '%';
  };
  video.src = item.preview_url || '/media/' + encodeURIComponent(item.id) + '/preview';
  video.play().then(() => { layer.hidden = false; }, finish);
}

export function attachPreview(thumbnail, item, delayMs) {
  // Keep the Watch link's native title tooltip off the playing video.
  thumbnail.title = '';
  thumbnail.onpointerenter = event => {
    if (event.pointerType === 'touch' || event.buttons || document.hidden) return;
    stop();
    const preview = { thumbnail };
    active = preview;
    preview.timer = setTimeout(() => play(preview, item), delayMs);
  };
  thumbnail.onpointerleave = thumbnail.onpointercancel = () => {
    if (active?.thumbnail === thumbnail) stop();
  };
}

export function previewUrl(url, target) {
  if (!active?.layer || active.layer.hidden || !active.thumbnail.contains(target)) return url;
  return url + '&t=' + Math.floor(active.video.currentTime);
}

window.addEventListener('pagehide', stop);
document.addEventListener('visibilitychange', stop);
document.addEventListener('keydown', event => {
  if (event.key === 'Escape') stop();
});
