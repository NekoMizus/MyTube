import { $, data, info, el, button, clock, modal, toast } from './ui.js';
import { setupTabs } from './search-tabs.js';
import { prose } from './comments.js';

function searchTerm(value) {
  const text = value.trim();
  if (/^(https?:\/\/|\/watch\?)/i.test(text)) {
    try {
      const url = new URL(text, location.origin);
      if (url.hostname === 'youtu.be') return url.pathname.slice(1);
      return url.searchParams.get('v') || url.searchParams.get('nv') ||
        url.pathname.match(/^\/(?:watch|shorts)\/([^/]+)/)?.[1] || text;
    } catch { /* Search as text. */ }
  }
  return text;
}

export function reportDuplicate(videos) {
  const candidates = videos.filter(item => item.id !== info.id);
  const input = el('input');
  input.type = 'search';
  input.placeholder = 'Title, channel, link or video ID';
  input.ariaLabel = 'Find the other video';
  const results = el('div', 'duplicate-results');
  const status = el('p', 'secondary');
  status.setAttribute('role', 'status');
  const send = button('Send report', null, 'pill blue');
  const form = el('form', 'duplicate-form', el('p', '', 'Find another copy of ', el('strong', '', info.title)),
    input, results, status, send);
  function search() {
    const words = searchTerm(input.value).toLowerCase().split(/\s+/);
    results.replaceChildren();
    send.disabled = true;
    for (const item of candidates) {
      const site = item.id.startsWith('nv:') ? 'Nico' : 'YouTube';
      const label = [site, item.channel || item.uploader_id, item.id].filter(Boolean).join(' · ');
      const text = (item.title + ' ' + label).toLowerCase();
      if (!words.every(word => text.includes(word))) continue;
      const choice = el('input');
      choice.type = 'radio';
      choice.name = 'other_id';
      choice.value = item.id;
      choice.required = true;
      choice.onchange = () => send.disabled = false;
      results.append(el('label', '', choice, el('span', 'grow', item.title, el('span', 'secondary', label))));
      if (results.childElementCount === 20) break;
    }
    status.textContent = results.childElementCount ? 'An admin will compare both videos.' : 'No other matching videos in your library.';
  }
  input.oninput = search;
  form.onsubmit = async event => {
    event.preventDefault();
    if (send.disabled) return;
    const body = new FormData(form);
    body.set('video_id', info.id);
    send.disabled = true;
    form.inert = true;
    try {
      const response = await fetch('/duplicates', {
        method:'POST', mode:'same-origin', redirect:'error', body,
        headers:{'X-CSRF-Token':document.body.dataset.csrf}
      });
      const result = await response.json();
      if (!response.ok) {
        status.textContent = result.error || 'Reload to check your permissions.';
        return;
      }
      if (form.isConnected) $('#dialog').close();
      toast(result.reported ? 'Duplicate reported for review' : 'This pair has already been reported');
    } catch {
      status.textContent = 'Couldn’t send the report. Check your connection and try again.';
    } finally {
      form.inert = false;
      send.disabled = false;
    }
  };
  search();
  modal('Report as duplicate', form);
  input.focus();
}

function stats(item) {
  const date = item.timestamp ? new Date(item.timestamp * 1000) : null;
  const exactDate = date?.toLocaleDateString('en-US', {month:'short',day:'numeric',year:'numeric',
    timeZone:data.alternates.length ? 'UTC' : undefined});
  return [item.view_count != null && item.view_count.toLocaleString('en-US') + ' views', exactDate].filter(Boolean).join('  ');
}

function facts(item) {
  const metrics = [item.duration && clock(item.duration), item.height && item.height + 'p', item.language,
    item.like_count != null && item.like_count.toLocaleString('en-US') + ' likes',
    item.comment_count != null && item.comment_count.toLocaleString('en-US') + ' comments'];
  const details = el('div', 'grow', el('strong', '', item.title),
    el('div', '', [item.channel, item.uploader_id || item.channel_id].filter(Boolean).join(' · ')),
    el('div', 'secondary', metrics.filter(Boolean).join(' · ')),
    el('div', 'secondary', [item.topic, ...(item.tags || [])].filter(Boolean).join(' · ')));
  if (!item.thumbnail) return [details];
  const image = el('img');
  image.alt = '';
  image.src = item.thumbnail;
  image.loading = 'lazy';
  return [image, details];
}

if (data.alternates.length) {
  setupTabs([...document.querySelectorAll('#source-tabs button')]);
  data.alternates.forEach((item, index) => {
    const panel = $('#source-' + (index + 1));
    panel.querySelector('.source-facts').append(...facts(item));
    panel.querySelector('.source-stats').textContent = stats(item);
    panel.querySelector('.prose').append(prose(item.description || 'No description available.'));
  });
}

export function renderMetadata() {
  $('#source-0 .source-facts')?.replaceChildren(...facts(info));
  $('#stats').title = stats(info);
}
