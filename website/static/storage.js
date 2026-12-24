// The first account kept the original library keys when accounts were added.
export function accountPrefix(userId) {
  return userId === '1' ? 'mytube:' : 'mytube:user:' + userId + ':';
}

export function removeReplays(storage, account, redirects, id) {
  const prefix = account + 'replays:';
  for (const key of Object.keys(storage)) {
    if (!key.startsWith(prefix)) continue;
    const video = key.slice(prefix.length);
    if (id === undefined || (redirects.get(video) || video) === id) storage.removeItem(key);
  }
}

const preferences = new Set([
  'history', 'historyPaused', 'searchHistory', 'searchHistoryPaused', 'subscriptions',
  'saved', 'saved-cards', 'dismissed', 'compact', 'autoMini', 'autoplay', 'playbackMode',
  'playlistPlaybackMode', 'ambient', 'stable', 'volume', 'muted', 'scrollingComments', 'sponsorBlock'
]);

export function browserData(storage, userId) {
  const prefix = accountPrefix(userId);
  const data = {};
  for (let index = 0; index < storage.length; index++) {
    const key = storage.key(index);
    if (!key?.startsWith(prefix)) continue;
    const name = key.slice(prefix.length);
    // The admin prefix also matches every member. Only read known MyTube keys.
    if (!preferences.has(name) && !/^(bookmarks|position|posts|rating|replays|votes):/.test(name)) continue;
    const value = storage.getItem(key);
    try {
      data[name] = JSON.parse(value);
    } catch {
      // Preserve an unreadable entry without losing the rest of the export.
      data[name] = value;
    }
  }
  return data;
}
