// A channel page can own several upload lists. Keep the original source
// available for labels and tabs even when the lists are sorted together.
export function channelVideos({ channel, channels, owner, sourceKey }, videos) {
  const profile = channels.get(channel);
  const sources = new Map(profile?.sources?.map(item => [item.channel_id, item]));
  const labels = new Map();
  for (const [id, item] of sources) {
    const site = id.startsWith('nv:') ? 'Nico' : 'YouTube';
    const ambiguous = profile.sources.some(other => other !== item && other.channel === item.channel &&
      other.channel_id.startsWith('nv:') === id.startsWith('nv:'));
    labels.set(id, [site, item.channel, ambiguous && (item.uploader_id || id)].filter(Boolean).join(' · '));
  }

  const uploads = channel ? videos.filter(video => {
    if (video.unknown_channel || owner(video) !== channel) return false;
    // Once a provider has a real list, leave out its name-only suggestions.
    const source = sources.get(sourceKey(video)) || profile;
    return !source?.listed || video.local || video.channel_id === source.channel_id;
  }) : [];

  function sorted(sort, selected) {
    const items = uploads.filter(video => !selected || sourceKey(video) === selected);
    items.sort((a,b) => (b.timestamp || 0) - (a.timestamp || 0) || (a.list_position || 0) - (b.list_position || 0));
    if (sort === 'Popular') items.sort((a,b) => (b.view_count || 0) - (a.view_count || 0));
    if (sort === 'Oldest') items.reverse();
    return items;
  }

  // A local-only viewer may have downloads from just the secondary channel.
  const available = profile?.layout === 'tabs' ? new Set(uploads.map(sourceKey)) : null;
  const initial = available && [...sources.keys()].find(id => available.has(id));
  return { labels, total:uploads.length, sorted, initial };
}

// Keep the order of the active list, including a manual Watch later order.
export function uploadSection(items, requested, { channel, canGetShorts }) {
  const hasShorts = items.some(item => item.is_short);
  if (!hasShorts && !canGetShorts) return { items };
  const onlyShorts = hasShorts && items.every(item => item.is_short);
  const fallback = channel ? (onlyShorts ? 'shorts' : 'videos') : 'all';
  const section = ['videos', 'shorts'].includes(requested) ? requested : fallback;
  if (section === 'all') return { items, section };
  return { items:items.filter(item => !!item.is_short === (section === 'shorts')), section };
}
