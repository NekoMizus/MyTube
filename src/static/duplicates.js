import { $, data, info, el, button, modal, toast } from './ui.js';

function searchTerm(value, kind) {
  const text = value.trim();
  if (/^(https?:\/\/|\/(?:watch)?\?)/i.test(text)) {
    try {
      const url = new URL(text, location.origin);
      if (kind === 'channel') {
        const path = decodeURIComponent(url.pathname);
        return url.searchParams.get('channel') || path.match(/^\/(?:channel\/|user\/)?([^/]+)/)?.[1] || text;
      }
      if (url.hostname === 'youtu.be') return url.pathname.slice(1);
      return url.searchParams.get('v') || url.searchParams.get('nv') ||
        url.pathname.match(/^\/(?:watch|shorts)\/([^/]+)/)?.[1] || text;
    } catch { /* Search as text. */ }
  }
  return text;
}

export function reportDuplicate(videos) {
  report('video', info.id, info.title, videos);
}

export function reportChannel(profile) {
  const choices = data.channels.map(item => ({
    id:item.channel_id, title:item.channel, uploader_id:item.uploader_id
  }));
  report('channel', profile.channel_id, profile.channel, choices);
}

function report(kind, id, title, choices) {
  const channel = kind === 'channel';
  const candidates = choices.filter(item => item.id !== id);
  const input = el('input');
  input.type = 'search';
  input.placeholder = channel ? 'Name, handle, link or channel ID' : 'Title, channel, link or video ID';
  input.ariaLabel = 'Find the other ' + kind;
  const results = el('div', 'duplicate-results');
  const status = el('p', 'secondary');
  status.setAttribute('role', 'status');
  const send = button('Send report', null, 'pill blue');
  const form = el('form', 'duplicate-form', el('p', '', channel ? 'Find another channel for ' : 'Find another copy of ', el('strong', '', title)),
    input, results, status, send);
  function search() {
    const words = searchTerm(input.value, kind).toLowerCase().split(/\s+/);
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
    status.textContent = results.childElementCount ? 'An admin will compare both ' + kind + 's.' :
      'No other matching ' + kind + 's in your library.';
  }
  input.oninput = search;
  form.onsubmit = async event => {
    event.preventDefault();
    if (send.disabled) return;
    const body = new FormData(form);
    body.set(kind + '_id', id);
    send.disabled = true;
    form.inert = true;
    try {
      const response = await fetch(channel ? '/duplicates/channels' : '/duplicates', {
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
