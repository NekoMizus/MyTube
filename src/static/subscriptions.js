// Start with the directory so profiles with no videos still appear in Manage.
export function subscriptionFeed({ channels, owner }, videos, subscribed) {
  const followed = new Map();
  for (const [key, item] of channels) {
    if (subscribed(item)) followed.set(key, { item, total:0 });
  }
  const items = [];
  for (const video of videos) {
    if (video.unknown_channel) continue;
    const profile = followed.get(owner(video));
    if (!profile) continue;
    profile.total++;
    items.push(video);
  }
  const profiles = [...followed.values()].sort((a,b) => a.item.channel.localeCompare(b.item.channel));
  return { items, profiles };
}
