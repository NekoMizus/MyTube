import { el } from './ui.js';

export const channelKey = item => item.unknown_channel ? null : item.channel_id || item.uploader_id || item.channel;
export const channelUrl = item => '/?channel=' + encodeURIComponent(channelKey(item));

export function channelDirectory(profiles, videos, requestedChannel) {
  const channels = new Map(profiles.map(item => [item.channel_id, item]));
  const pages = new Map();
  const handles = new Map();
  for (const profile of profiles) {
    for (const source of profile.sources || [profile]) {
      pages.set(source.channel_id, profile.channel_id);
      if (source.uploader_id) handles.set(source.uploader_id, source.channel_id);
    }
  }
  // Keep older handle links and suggestions that have only a display name working.
  const names = new Map(videos.filter(v => v.uploader_id).map(v => [v.channel, handles.get(v.uploader_id) || channelKey(v)]));
  const sourceKey = item => item.channel_id || handles.get(item.uploader_id) || item.uploader_id ||
    names.get(item.channel) || item.channel;
  const owner = item => pages.get(sourceKey(item)) || sourceKey(item);
  for (const item of videos) {
    if (item.unknown_channel) continue;
    const key = owner(item);
    if (!channels.has(key)) channels.set(key, item);
    else if (item.avatar && !channels.get(key).avatar) channels.get(key).avatar = item.avatar;
  }
  const requested = handles.get(requestedChannel) || requestedChannel;
  const channel = pages.get(requested) || requested;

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

  return { channel, channels, owner, sourceKey, avatar };
}
