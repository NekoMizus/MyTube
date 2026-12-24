import { feedSettings as settings, menuItem, storage, toast, watchHistory } from './ui.js';
import { creatorKey, explainHome, rankedHomePages, rank } from './ranking.js';
import { isSubscribed } from './channel.js';
import { channelKey } from './directory.js';

const hidden = new Set(storage.get('dismissed', []));
const muted = new Set();
export const scores = new WeakMap();
export const explanations = new WeakMap();
export const hasHidden = () => settings.personal || hidden.size > 0 || muted.size > 0;
const visible = item => !hidden.has(item.id) && !muted.has(creatorKey(item));

async function change(body) {
  try {
    const response = await fetch('/settings/exclusions', {
      method:'POST', mode:'same-origin', redirect:'error',
      headers: {'X-CSRF-Token': document.body.dataset.csrf, 'X-MyTube':'suggestions'}, body
    });
    if (response.status === 204) return true;
  } catch { /* Keep the currently displayed feed intact on failure. */ }
  toast('Couldn’t save your suggestion settings.');
  return false;
}

// Bring forward dismissals made before account-wide exclusions were available.
async function migrate() {
  const ids = [...hidden].filter(id => typeof id === 'string' && /^[\w-]{11}$/.test(id));
  for (let i = 0; i < ids.length; i += 200) {
    const body = new URLSearchParams({action:'migrate'});
    for (const id of ids.slice(i, i + 200)) body.append('video', id);
    if (!await change(body)) return;
  }
  storage.set('dismissed', []);
}
const migration = hidden.size ? migrate() : Promise.resolve();

export function hideOptions(item, render) {
  async function hide(kind) {
    const video = kind === 'video';
    const target = video ? item.id : channelKey(item);
    if (await change(new URLSearchParams({kind, target, label:video ? item.title : item.channel}))) {
      if (video) hidden.add(target);
      else muted.add(creatorKey(item));
      settings.personal = true;
      render();
      toast('Suggestion hidden. Manage exclusions in Settings.');
    }
  }
  const options = [menuItem('close', 'Not interested', () => hide('video'))];
  if (!item.unknown_channel) options.push(menuItem('person', 'Don’t recommend channel', () => hide('channel')));
  return options;
}

export async function restore() {
  await migration;
  if (await change(new URLSearchParams({action:'restore'}))) {
    storage.set('dismissed', []);
    location.reload();
  }
}

export function homeSuggestions(candidates) {
  const items = candidates.filter(visible);
  const state = settings.weights.random ? {} : viewerState(items);
  const pages = rankedHomePages(items, settings.weights, {...state, scores, explanations});
  return (page, filter, compare, fromStart, selectBlocks) => {
    const include = hidden.size || muted.size ? item => visible(item) && (!filter || filter(item)) : filter;
    return pages(page, include, compare, fromStart, selectBlocks);
  };
}

function viewerState(items) {
  const subscriptions = storage.get('subscriptions', []);
  const state = {history:watchHistory.recent, liked:new Set(), partial:new Set(), subscribed:new Set()};
  for (const item of items) {
    if (storage.get('rating:' + item.id, 0) === 1) state.liked.add(item.id);
    if (storage.get('position:' + item.id, 0) > 0) state.partial.add(item.id);
    if (isSubscribed(subscriptions, item)) state.subscribed.add(item.id);
  }
  return state;
}

export function suggestions(candidates, current = null) {
  const items = candidates.filter(visible);
  const state = current || settings.weights.random ? {} : viewerState(items);
  return rank(items, settings.weights, {...state, scores, explanations}, current);
}

// A direct visit has no incoming score. Diversity needs the other Home ranks too.
export async function homeScore(id) {
  const response = await fetch('/library/recommendations', {mode:'same-origin', redirect:'error'});
  if (!response.ok) throw new Error();
  const {user, videos, weights, rule_labels:labels} = await response.json();
  if (String(user) !== document.body.dataset.user) throw new Error();
  if (weights.random) return {message:'Shuffle all is on. Home doesn’t score videos.'};
  const items = videos.filter(visible);
  const item = items.find(video => video.id === id);
  if (!item) return {message:'This video isn’t in your Home recommendations.'};
  return {...explainHome(items, item, weights, viewerState(items)), labels};
}
