import { el, feedSettings, icon } from './ui.js';
import { watchQueue } from './jobs.js';

const mode = feedSettings.availability ?? 'undownloaded';
const indicators = {
  undownloaded: ['cloud-download', 'Download and watch'],
  downloaded: ['check-circle', 'Downloaded'],
  queued: ['clock', 'Download queued'],
  running: ['downloading', 'Downloading'],
  failed: ['download-failed', 'Download failed. Open to retry']
};

let sequence = 0;
let states = new Map();
let timer, pending = false, recheck = false;
const updates = new WeakMap();

// One queue snapshot serves all cards, including repeated playlist entries.
async function refresh() {
  clearTimeout(timer);
  if (document.hidden || !document.querySelector('[data-download-id]')) return;
  if (pending) {
    recheck = true;
    return;
  }
  recheck = false;
  pending = true;
  try {
    const response = await fetch('/jobs/availability', {mode:'same-origin', redirect:'error'});
    if (!response.ok) return;
    const result = await response.json();
    if (String(result.user) !== document.body.dataset.user) return;
    states = new Map(Object.entries(result.videos));
  } catch {
    // Keep the last known state while the server is unreachable.
  } finally {
    pending = false;
  }
  let active = false;
  for (const thumb of document.querySelectorAll('[data-download-id]')) {
    const state = states.get(thumb.dataset.downloadId);
    updates.get(thumb)(state);
    if (state === 'queued' || state === 'running') active = true;
  }
  if (recheck || active) timer = setTimeout(refresh, recheck ? 0 : 2000);
}

document.addEventListener('visibilitychange', refresh);
window.addEventListener('pageshow', event => { if (event.persisted) refresh(); });
watchQueue?.addEventListener('message', refresh);

export function addAvailability(item, thumbnail, link) {
  if (mode === 'disabled' || (item.local && mode === 'undownloaded')) return;
  const badge = el('span', 'availability');
  badge.id = 'availability-' + ++sequence;
  badge.ariaHidden = 'true';
  const description = link.getAttribute('aria-describedby');
  function update(state = 'undownloaded') {
    if (badge.dataset.state === state) return;
    badge.dataset.state = state;
    const category = state === 'downloaded' ? 'downloaded' : 'undownloaded';
    if (mode !== 'both' && mode !== category) {
      badge.remove();
      if (description) link.setAttribute('aria-describedby', description);
      else link.removeAttribute('aria-describedby');
      return;
    }
    const [symbol, label] = indicators[state];
    badge.title = badge.ariaLabel = label;
    badge.replaceChildren(icon(symbol));
    link.setAttribute('aria-describedby', description ? badge.id + ' ' + description : badge.id);
    thumbnail.append(badge);
  }
  if (item.local) return update('downloaded');
  thumbnail.dataset.downloadId = item.id;
  updates.set(thumbnail, update);
  update(states.get(item.id));
  if (!pending) {
    clearTimeout(timer);
    timer = setTimeout(refresh, 0);
  }
}
