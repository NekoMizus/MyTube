import { createSearchHistory, createWatchHistory } from './history.js';
import { accountPrefix, removeReplays } from './storage.js';

export const $ = selector => document.querySelector(selector);
export const data = JSON.parse($('#watch-data, #home-data, #playlist-data')?.textContent || '{}');
export const info = data.video;
export const feedSettings = JSON.parse($('#recommendation-data')?.textContent || '{}');
export const clamp = (n, min, max) => Math.max(min, Math.min(n, max));
const counts = new Intl.NumberFormat('en-US', {notation:'compact', maximumSignificantDigits:3, roundingMode:'trunc'});
export const compact = n => counts.format(n);
export const storagePrefix = accountPrefix(document.body.dataset.user);
const redirects = new Map(Object.entries(JSON.parse($('#video-redirects')?.textContent || '{}')));
const channelRedirects = new Map();
for (const profile of data.channels || []) {
  for (const source of profile.sources || []) {
    channelRedirects.set(source.channel_id, profile);
    if (source.uploader_id) channelRedirects.set(source.uploader_id, profile);
  }
}
export const mergedChannel = item => channelRedirects.get(item.channel_id || item.uploader_id) || item;

export const storage = {
  get(key, fallback) {
    try {
      const value = JSON.parse(localStorage.getItem(storagePrefix + key));
      if (Array.isArray(fallback) && !Array.isArray(value)) return fallback;
      if (channelRedirects.size && key === 'subscriptions' && Array.isArray(value)) {
        return [...new Set(value.map(id => channelRedirects.get(id)?.channel_id || id))];
      }
      if (redirects.size && (key === 'saved' || key === 'history') && Array.isArray(value)) {
        return [...new Set(value.map(id => redirects.get(id) || id))];
      }
      return value ?? fallback;
    } catch { return fallback; }
  },
  set(key, value) {
    try {
      localStorage.setItem(storagePrefix + key, JSON.stringify(value));
      return true;
    } catch {
      toast("Couldn't save this change in your browser");
      return false;
    }
  }
};
export const watchHistory = createWatchHistory(storage, id => {
  try { removeReplays(localStorage, storagePrefix, redirects, id); }
  catch { toast("Couldn't clear replay counts in your browser"); }
});
export const searchHistory = createSearchHistory(storage);

export function clock(value) {
  const seconds = Math.max(0, Math.floor(value || 0));
  const pad = n => String(n).padStart(2, '0');
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor(seconds / 60) % 60;
  return (hours ? hours + ':' + pad(minutes) : minutes) + ':' + pad(seconds % 60);
}

export function ago(timestamp) {
  const diff = Date.now() / 1000 - timestamp;
  for (const [length, unit] of [[31536000,'year'], [2592000,'month'], [604800,'week'],
    [86400,'day'], [3600,'hour'], [60,'minute']]) {
    if (diff >= length) {
      const n = Math.floor(diff / length);
      return n + ' ' + unit + (n > 1 ? 's' : '') + ' ago';
    }
  }
  return 'just now';
}

export function el(tag, style, ...content) {
  const node = document.createElement(tag);
  if (style) node.className = style;
  node.append(...content);
  return node;
}

export function icon(name, style='') {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('class', 'icon ' + style);
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS(ns, 'use');
  use.setAttribute('href', '/static/icons.svg#' + name);
  svg.append(use);
  return svg;
}

export function button(label, click, style='', ...children) {
  const btn = el('button', style, ...(children.length ? children : [label]));
  btn.ariaLabel = label;
  btn.onclick = click;
  return btn;
}

export function menuItem(name, label, action) {
  const children = name ? [icon(name), label] : [label];
  if (typeof action === 'string') {
    const link = el('a', 'menu-item', ...children);
    link.href = action;
    return link;
  }
  return button(label, action, 'menu-item', ...children);
}

let toastTimeout;
export function toast(text) {
  const node = $('#toast');
  node.textContent = text;
  node.hidden = false;
  clearTimeout(toastTimeout);
  toastTimeout = setTimeout(() => node.hidden = true, 2800);
}

const popup = $('#popup');
const dialog = $('#dialog');
let owner;
export function closeMenu() {
  popup.hidden = true;
  owner?.setAttribute('aria-expanded', 'false');
  owner = null;
}
export function menu(anchor, ...items) {
  const same = owner === anchor;
  closeMenu();
  if (same) return;
  owner = anchor;
  owner.setAttribute('aria-expanded', 'true');
  popup.replaceChildren(...items);
  popup.hidden = false;
  const box = anchor.getBoundingClientRect();
  const left = clamp(box.left, 8, innerWidth - popup.offsetWidth - 8);
  const top = box.bottom + popup.offsetHeight + 12 > innerHeight
    ? box.top - popup.offsetHeight - 4 : box.bottom + 4;
  popup.style.left = left + 'px';
  popup.style.top = Math.max(8, top) + 'px';
}
popup.onclick = closeMenu;
document.addEventListener('pointerdown', event => {
  if (!popup.contains(event.target) && !owner?.contains(event.target)) closeMenu();
});
window.addEventListener('resize', closeMenu);
window.addEventListener('scroll', closeMenu);
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && owner) {
    owner.focus();
    closeMenu();
    event.preventDefault();
  }
});

export function modal(title, ...content) {
  $('#dialog-title').textContent = title;
  $('#dialog-body').replaceChildren(...content);
  dialog.showModal();
}
$('#dialog .circle').onclick = () => dialog.close();
dialog.onclick = event => {
  if (event.target === dialog) dialog.close();
};

export async function copy(value) {
  try {
    await navigator.clipboard.writeText(value);
    if (dialog.open) dialog.close();
    toast('Copied to clipboard');
  } catch {
    const input = el('input');
    input.type = 'url';
    input.readOnly = true;
    input.value = value;
    modal('Copy link', el('div', 'copy-row', input));
    input.select();
  }
}

export function search() {
  $('header').classList.add('searching');
  $('#query').focus();
  $('#query').select();
}

export function shortcuts() {
  const rows = info ? [
    ['Play or pause','K / Space'],['Seek 5 seconds','← / →'],['Seek 10 seconds','J / L'],
    ['Previous or next chapter','Ctrl / ⌥ + ← / →'],['Jump to a percentage','0 – 9'],
    ['Add or jump to a bookmark','Shift + 0 – 9'],['Delete a bookmark','Ctrl + Shift + 0 – 9'],
    ['Start or end','Home / End'],['Previous or next frame while paused',', / .'],
    ['Set loop start or end','[ / ]'],['Clear A–B loop','\\'],
    ['Decrease or increase speed','< / >'],['Play at 2×','Hold Space'],
    ['Mute','M'],['Adjust volume','↑ / ↓'],['Toggle captions','C'],
    ...($('#scroll-comments') ? [['Toggle scrolling comments','D']] : []),
    ['Caption size','− / +'],['Caption opacity','O'],['Caption background','W'],
    ['Theater mode','T'],['Full screen','F'],['Miniplayer','I'],['Exit player mode','Esc'],
    ['Previous or next video','Shift + P / N']
  ] : $('#short-feed') ? [
    ['Play or pause','K / Space'],['Previous or next Short','↑ / ↓'],
    ['Seek 5 seconds','← / →'],['Mute','M'],['Full screen','F'],['Close comments','Esc']
  ] : [['Close menu or dialog','Esc']];
  if ($('#query')) rows.push(['Search','/']);
  rows.push(['Keyboard shortcuts','?']);
  modal('Keyboard shortcuts', ...rows.map(([name, keys]) => el('div','key-row',name,el('kbd','',keys))));
}
