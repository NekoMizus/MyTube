import { downloadJob } from './jobs.js';
import { $, button, compact, el, icon, modal, storage, toast } from './ui.js';

export const channelKey = item => item.unknown_channel ? null : item.channel_id || item.uploader_id || item.channel;
export const channelUrl = item => '/?channel=' + encodeURIComponent(channelKey(item));

export function channelDirectory(profiles, videos, requestedChannel) {
  const channels = new Map(profiles.map(item => [item.channel_id, item]));
  const handles = new Map(profiles.filter(c => c.uploader_id).map(c => [c.uploader_id, c.channel_id]));
  // Keep older handle links and suggestions that have only a display name working.
  const names = new Map(videos.filter(v => v.uploader_id).map(v => [v.channel, handles.get(v.uploader_id) || channelKey(v)]));
  const owner = item => item.channel_id || handles.get(item.uploader_id) || item.uploader_id ||
    names.get(item.channel) || item.channel;
  for (const item of videos) {
    if (item.unknown_channel) continue;
    const key = owner(item);
    if (!channels.has(key)) channels.set(key, item);
    else if (item.avatar && !channels.get(key).avatar) channels.get(key).avatar = item.avatar;
  }
  const channel = handles.get(requestedChannel) || requestedChannel;

  function avatar(item) {
    const name = item.channel;
    const node = el('span','avatar',Array.from(name)[0].toUpperCase());
    node.ariaHidden = 'true';
    const photo = !item.unknown_channel && channels.get(owner(item))?.avatar;
    if (photo) {
      const image = el('img');
      image.alt = '';
      image.loading = 'lazy';
      image.src = photo;
      image.onerror = () => image.remove();
      node.append(image);
    }
    const hue = Array.from(name).reduce((n, ch) => (n * 31 + ch.codePointAt(0)) % 360, 0);
    node.style.backgroundColor = 'hsl(' + hue + ' 52% 38%)';
    return node;
  }

  return { channel, channels, owner, avatar };
}

// Subscriptions saved before channel IDs were available use handles or display names.
export function isSubscribed(subscriptions, item) {
  if (!item || item.unknown_channel) return false;
  return subscriptions.includes(channelKey(item)) || subscriptions.includes(item.uploader_id || item.channel);
}

export function setupSubscription(item) {
  const sub = $('#subscribe');
  if (item.unknown_channel) {
    sub.hidden = true;
    return;
  }
  function render() {
    const joined = isSubscribed(storage.get('subscriptions', []), item);
    sub.classList.toggle('white', !joined);
    sub.ariaPressed = String(joined);
    sub.replaceChildren(...(joined ? [icon('bell'), 'Subscribed'] : ['Subscribe']));
  }
  sub.onclick = () => {
    const subscriptions = storage.get('subscriptions', []);
    if (isSubscribed(subscriptions, item)) {
      storage.set('subscriptions', subscriptions.filter(id =>
        id !== channelKey(item) && id !== (item.uploader_id || item.channel)));
    } else {
      storage.set('subscriptions', [...subscriptions, channelKey(item)]);
    }
    render();
  };
  render();
}

async function update(container, url, body) {
  const status = container.querySelector('[role=status]');
  const controls = container.querySelectorAll('input, button[data-update], .channel-form button');
  for (const control of controls) control.disabled = true;
  status.textContent = url.endsWith('/metadata') || body?.get('mode') === 'discover' ? 'Updating channel details…' :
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
      toast('Channel added. Refresh to see it in your library.');
      return;
    }
    const page = channelUrl(result);
    if (result.missing) {
      const link = el('a', '', 'Open channel');
      link.href = page;
      status.replaceChildren('Channel saved. Some thumbnails were unavailable. ', link);
    } else {
      location.assign(page);
    }
  } catch {
    status.textContent = 'Couldn’t update this channel. Check your connection and try again.';
  } finally {
    for (const control of controls) control.disabled = false;
  }
}

export function addChannel() {
  const form = $('#add-channel').content.firstElementChild.cloneNode(true);
  form.onsubmit = event => {
    event.preventDefault();
    update(form, form.action, new FormData(form));
  };
  modal('Add a channel', form);
  form.querySelector('input').focus();
}

export function showProfile(item, photo, total) {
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
  const stats = [];
  if (item.uploader_id) stats.push(item.uploader_id);
  if (item.channel_follower_count != null) stats.push(compact(item.channel_follower_count) + ' subscribers');
  stats.push(total.toLocaleString() + (total === 1 ? ' video' : ' videos'));
  $('#channel-stats').textContent = stats.join(' • ');
  if (item.description) {
    const details = $('#channel-description');
    details.hidden = false;
    details.querySelector('span').textContent = item.description;
    details.onclick = () => modal(item.channel, el('p', 'channel-about', item.description));
  }
  setupSubscription(item);
  for (const control of profile.querySelectorAll('[data-update]')) {
    control.hidden = !item.channel_id;
    control.onclick = () => update(profile, '/channels/' + item.channel_id + '/' + control.dataset.update);
  }
  if ($('#create') && !item.channel_id && item.uploader_id?.startsWith('@')) {
    $('.profile-actions').append(button('Add channel', () => {
      addChannel();
      $('#channel-address').value = item.uploader_id;
    }, 'pill'));
  }
}

export function discoverChannel(channel, profile) {
  if (!$('#create') || !channel || profile?.profile_loaded) return;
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
