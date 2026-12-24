import { $, ago, el, icon, menuItem, modal, toast } from './ui.js';
import { addAvailability } from './availability.js';

const initial = JSON.parse($('#notification-data').textContent);
let channels = new Set(initial.channels);
export const hasBell = id => channels.has(id);

function badge(unread) {
  const count = $('#unread');
  count.hidden = !unread;
  count.textContent = unread > 99 ? '99+' : String(unread);
  $('#notifications').ariaLabel = unread ? 'Notifications, ' + unread + ' unread' : 'Notifications';
}

let revision = 0;
let changingBell = false;
async function request(url, body) {
  const version = ++revision;
  const options = {mode:'same-origin', redirect:'error'};
  if (body) Object.assign(options, {method:'POST', headers:{'X-CSRF-Token':document.body.dataset.csrf}, body});
  const response = await fetch(url, options);
  if (!response.ok) throw new Error();
  const result = await response.json();
  if (result.user !== initial.user) throw new Error();
  if (version === revision) {
    const changed = channels.size !== result.channels.length || result.channels.some(id => !channels.has(id));
    channels = new Set(result.channels);
    badge(result.unread);
    // Local changes refresh their controls after saving the browser subscription.
    if (changed && !changingBell) window.dispatchEvent(new Event('bellschange'));
  }
  return result;
}

export async function setBell(id, enabled) {
  changingBell = true;
  try {
    await request('/channels/' + encodeURIComponent(id) + '/notifications',
      new URLSearchParams({enabled:enabled ? '1' : '0'}));
  } finally {
    changingBell = false;
  }
}

function uploadLink(item) {
  const text = el('span','notification-text',el('strong','',item.title),
    el('span','secondary',item.channel),el('span','secondary',ago(item.timestamp)));
  const image = el('img');
  image.alt = '';
  image.loading = 'lazy';
  const thumb = el('span','thumb',image);
  image.onerror = () => image.replaceWith(icon('play'));
  if (item.thumbnail) image.src = item.thumbnail;
  else image.replaceWith(icon('play'));
  const link = el('a','menu-item upload-link',text,thumb);
  addAvailability(item, thumb, link);
  link.href = item.url + '&play=1';
  if (item.unread) {
    link.classList.add('new');
    link.ariaLabel = 'New upload from ' + item.channel + ', ' + item.title;
  }
  return link;
}

export function setupNotifications(refreshSubscription) {
  badge(initial.unread);
  const control = $('#notifications');
  control.onclick = async () => {
    if (changingBell || control.ariaBusy === 'true') return;
    control.ariaBusy = 'true';
    try {
      const {videos} = await request('/notifications/read', new URLSearchParams());
      refreshSubscription();
      const empty = channels.size ? 'No new uploads yet.' : 'Subscribe to a channel and turn on its bell to see new uploads here.';
      modal('Notifications', ...(videos.length ? videos.map(uploadLink) : [el('p','',empty)]),
        menuItem('subscriptions','View subscriptions','/?feed=subscriptions'));
    } catch {
      toast('Couldn’t load notifications. Check your connection and try again.');
    } finally {
      control.ariaBusy = 'false';
    }
  };

  async function refresh() {
    if (document.hidden || changingBell || control.ariaBusy === 'true' || $('#channel-bell')?.disabled) return;
    try {
      await request('/notifications');
      refreshSubscription();
    } catch { /* Keep the last known count until the next check. */ }
  }
  setInterval(() => { if (channels.size) refresh(); }, 60000);
  document.addEventListener('visibilitychange', refresh);
  window.addEventListener('pageshow', event => { if (event.persisted) refresh(); });
}
