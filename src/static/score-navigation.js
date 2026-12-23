import { explanations } from './discovery.js';
import { attachPreview, previewUrl } from './previews.js';
import { sampleId } from './telemetry.js';
import { feedSettings, storagePrefix } from './ui.js';

// Carry just the selected score, including through a download reload. Only
// a random identifier goes in the fragment, never history or scoring data.
const key = storagePrefix + 'recommendation';
export function scoredLink(item, url, newTab = false) {
  const explain = explanations.get(item);
  if (!explain) return url;
  const token = (newTab ? '#score-tab-' : '#score-') + sampleId();
  const score = {...explain(item), labels:feedSettings.rule_labels};
  try {
    if (newTab) {
      // New tabs don't share sessionStorage. Answer one request from the
      // destination without writing the viewer's comparisons to localStorage.
      const channel = new BroadcastChannel(key + token);
      channel.onmessage = event => {
        if (event.data === item.id) channel.postMessage(score);
        channel.close();
      };
      setTimeout(() => channel.close(), 60000);
    } else {
      sessionStorage.setItem(key, JSON.stringify({token, id:item.id, score}));
    }
    return url + token;
  } catch { return url; }
}

export function attachVideoLink(item, link, thumbnail, navigate) {
  const preview = thumbnail && item.local && feedSettings.hover_previews;
  if (preview) attachPreview(thumbnail, item.id, feedSettings.preview_delay_ms);
  const resume = preview && feedSettings.resume_previews;
  if (!resume && !navigate && !explanations.has(item)) return;
  const url = link.href;
  function prepare(event) {
    const newTab = event.type !== 'click' || event.ctrlKey || event.metaKey || event.shiftKey;
    if (event.altKey || event.defaultPrevented) return;
    const destination = resume ? previewUrl(url, event.target) : url;
    if (!newTab && navigate) {
      event.preventDefault();
      navigate(item, destination);
      return;
    }
    link.href = scoredLink(item, destination, newTab);
    setTimeout(() => { link.href = url; }, 0);
  }
  link.addEventListener('click', prepare);
  link.addEventListener('auxclick', event => { if (event.button === 1) prepare(event); });
  link.addEventListener('contextmenu', prepare);
}

function requestScore(token, id) {
  return new Promise(resolve => {
    const channel = new BroadcastChannel(key + token);
    const timeout = setTimeout(() => { channel.close(); resolve(null); }, 1500);
    channel.onmessage = event => {
      clearTimeout(timeout);
      channel.close();
      resolve(event.data);
    };
    channel.postMessage(id);
  });
}

export async function incomingScore(id) {
  const token = location.hash;
  if (!/^#score-(?:tab-)?[a-f0-9-]{32,36}$/.test(token)) {
    const entry = history.state?.[key];
    return entry?.id === id ? entry.score : null;
  }
  let score;
  try {
    if (token.startsWith('#score-tab-')) {
      score = await requestScore(token, id);
    } else {
      const saved = JSON.parse(sessionStorage.getItem(key));
      if (saved?.token === token && saved.id === id) {
        sessionStorage.removeItem(key);
        score = saved.score;
      }
    }
  } catch { /* A Home preview is still available if storage is blocked. */ }
  const url = location.pathname + location.search;
  try {
    history.replaceState({[key]:{id, score}}, '', url);
  } catch {
    // A large history can exceed the browser's per-entry size limit.
    history.replaceState(null, '', url);
  }
  return score;
}
