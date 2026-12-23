import { downloadJob } from './jobs.js';
import { hasBell, setBell } from './notifications.js';
import { $, button, compact, data, el, icon, modal, storage, storagePrefix, toast, mergedChannel } from './ui.js';
import { channelKey, channelUrl } from './directory.js';
import { reportChannel } from './duplicates.js';

// Subscriptions saved before channel IDs were available use handles or display names.
export function isSubscribed(subscriptions, item) {
  if (!item || item.unknown_channel) return false;
  item = mergedChannel(item);
  return hasBell(item.channel_id) || subscriptions.includes(channelKey(item)) ||
    subscriptions.includes(item.uploader_id || item.channel);
}

export async function unsubscribe(item) {
  // Leave the local subscription intact if the account's bell couldn't be turned off.
  if (hasBell(item.channel_id)) await setBell(item.channel_id, false);
  const subscriptions = storage.get('subscriptions', []);
  const remaining = subscriptions.filter(id => id !== channelKey(item) && id !== (item.uploader_id || item.channel));
  if (remaining.length !== subscriptions.length && !storage.set('subscriptions', remaining)) throw new Error();
}

let creator;
export function refreshSubscription() {
  if (!creator) return;
  const sub = $('#subscribe');
  const bell = $('#channel-bell');
  const joined = isSubscribed(storage.get('subscriptions', []), creator);
  const enabled = hasBell(creator.channel_id);
  sub.hidden = !!creator.unknown_channel;
  sub.classList.toggle('white', !joined);
  sub.ariaPressed = String(joined);
  sub.textContent = joined ? 'Subscribed' : 'Subscribe';
  bell.hidden = !joined || !(creator.channel_id || ($('#create') && creator.uploader_id?.startsWith('@')));
  bell.ariaPressed = String(enabled);
  bell.title = enabled ? 'Turn off upload notifications' : 'Turn on upload notifications';
  bell.replaceChildren(icon(enabled ? 'bell-on' : 'bell'));
}
window.addEventListener('storage', event => {
  if (event.key === storagePrefix + 'subscriptions') refreshSubscription();
});

export function setupSubscription(item) {
  item = mergedChannel(item);
  creator = item;
  const sub = $('#subscribe');
  const bell = $('#channel-bell');
  async function change(action) {
    const focused = document.activeElement;
    sub.disabled = bell.disabled = true;
    try {
      await action();
    } catch {
      toast('Couldn’t update your subscription. Reload to check your access and try again.');
    } finally {
      sub.disabled = bell.disabled = false;
      refreshSubscription();
      if (document.activeElement === document.body && (focused === sub || focused === bell)) {
        focused.focus({preventScroll:true});
      }
    }
  }
  bell.onclick = () => change(async () => {
    let id = item.channel_id;
    const enabled = !hasBell(id);
    if (enabled && !data.channels.some(channel => channel.channel_id === id)) {
      const response = await downloadJob('/channels', new URLSearchParams({
        mode:'discover', channel:id || item.uploader_id
      }));
      if (!response.ok) throw new Error();
      id = (await response.json()).channel_id;
      item.channel_id = id;
    }
    await setBell(id, enabled);
    // A bell from another browser also counts as a subscription while active.
    const subscriptions = storage.get('subscriptions', []);
    if (!subscriptions.includes(id)) storage.set('subscriptions', [...subscriptions, id]);
    if (!enabled) toast('Upload notifications off');
    else if ($('#create')) toast('Upload notifications on. MyTube checks daily.');
    else toast('Notifications on for uploads added to the library.');
  });
  sub.onclick = () => {
    const subscriptions = storage.get('subscriptions', []);
    if (isSubscribed(subscriptions, item)) return change(() => unsubscribe(item));
    storage.set('subscriptions', [...subscriptions, channelKey(item)]);
    refreshSubscription();
  };
  refreshSubscription();
}

async function update(container, url, body) {
  const status = container.querySelector('[role=status]');
  const controls = container.querySelectorAll('input, select, button[data-update], .channel-form button');
  const shorts = url.endsWith('/shorts') || body?.get('mode') === 'shorts';
  for (const control of controls) control.disabled = true;
  status.textContent = shorts ? 'Getting Shorts and saving thumbnails…' :
    url.endsWith('/metadata') || body?.get('mode') === 'discover' ? 'Updating channel details…' :
    'Loading videos and saving thumbnails. Large channels can take a few minutes.';
  try {
    const response = await downloadJob(url, body);
    if ([401, 403].includes(response.status)) {
      status.textContent = 'Reload to check your sign-in and download permissions.';
      return;
    }
    const result = await response.json();
    if (!response.ok) {
      status.textContent = result.error || 'Couldn’t update this channel.';
      return;
    }
    if (container.matches('form') && (!container.isConnected || !$('#dialog').open)) {
      toast(shorts ? 'Shorts check complete. Refresh to see the latest list.' : 'Channel added. Refresh to see it in your library.');
      return;
    }
    if (shorts && !result.shorts) {
      status.textContent = 'No Shorts found on this channel.';
      return;
    }
    const page = channelUrl(result) + (shorts ? '&tab=shorts' : '');
    if (result.missing || (shorts && container.matches('form'))) {
      const link = el('a', '', shorts ? 'View Shorts' : 'Open channel');
      link.href = page;
      const saved = shorts ? result.shorts.toLocaleString() + (result.shorts === 1 ? ' Short saved. ' : ' Shorts saved. ') :
        'Channel saved. ';
      status.replaceChildren(saved, result.missing ? 'Some thumbnails were unavailable. ' : '', link);
    } else {
      location.assign(page);
    }
  } catch {
    status.textContent = 'Couldn’t update this channel. Check your connection and try again.';
  } finally {
    for (const control of controls) control.disabled = false;
  }
}

function channelForm(mode) {
  const form = $('#add-channel').content.firstElementChild.cloneNode(true);
  form.onsubmit = event => {
    event.preventDefault();
    const body = new FormData(form);
    if (mode) body.set('mode', mode);
    update(form, form.action, body);
  };
  return form;
}

export function addChannel() {
  const form = channelForm();
  modal('Add a channel', form);
  form.querySelector('input').focus();
}

export function getShorts(item) {
  const form = channelForm('shorts');
  const input = form.elements.channel;
  input.value = item?.uploader_id?.startsWith('@') ? item.uploader_id : item?.channel_id || '';
  form.querySelector('label').textContent = 'YouTube channel URL, @handle or channel ID';
  form.querySelector('button').textContent = 'Get Shorts';
  form.querySelector('[role=status]').textContent = 'Save the Shorts list and thumbnails. Videos download when you watch them.';
  modal('Get Shorts', form);
  input.select();
}

export function channelStats(item, total) {
  const stats = [];
  if (item.uploader_id) stats.push(item.uploader_id);
  const followers = item.channel_follower_count;
  if (followers != null) stats.push(compact(followers) + (followers === 1 ? ' subscriber' : ' subscribers'));
  stats.push(total.toLocaleString() + (total === 1 ? ' video' : ' videos'));
  return stats;
}

export function showProfile(item, photo, total, updateSource) {
  const profile = $('#profile');
  if (item.banner) {
    $('#channel-banner').src = item.banner;
    $('#channel-banner').hidden = false;
  }
  profile.hidden = false;
  profile.prepend(photo);
  const title = $('#profile h1');
  title.textContent = item.channel;
  if (item.channel_is_verified) title.append(icon('verified'));
  $('#channel-stats').textContent = channelStats(item, total).join(' • ');
  if (item.description) {
    const details = $('#channel-description');
    details.hidden = false;
    details.querySelector('span').textContent = item.description;
    details.onclick = () => modal(item.channel, el('p', 'channel-about', item.description));
  }
  setupSubscription(item);
  if (data.channels.some(c => c.channel_id === item.channel_id)) {
    $('#report-channel').hidden = false;
    $('#report-channel').onclick = () => reportChannel(item);
  }
  for (const control of profile.querySelectorAll('[data-update]')) {
    control.hidden = !item.channel_id;
    control.onclick = () => update(profile, '/channels/' + encodeURIComponent(updateSource()) + '/' + control.dataset.update);
  }
  if ($('#create') && !item.channel_id && item.uploader_id?.startsWith('@')) {
    $('.profile-actions').append(button('Add channel', () => {
      addChannel();
      $('#channel-address').value = item.uploader_id;
    }, 'pill'));
  }
}

export function discoverChannel(channel, profile) {
  if (!$('#create') || !channel || profile?.sources || profile?.profile_loaded) return;
  if (!/^(UC[\w-]{22}|@[^/]+|nv:(?:ch:?[\w-]+|\d+))$/.test(channel)) return;
  const body = new FormData();
  body.set('channel', channel);
  body.set('mode', 'discover');
  const container = $('#profile');
  if (!profile) {
    container.hidden = false;
    $('.profile-actions').hidden = true;
    $('#profile h1').textContent = channel;
  }
  update(container, '/channels', body);
}
