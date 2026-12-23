// The first account kept the original library keys when accounts were added.
export function accountPrefix(userId) {
  return userId === '1' ? 'mytube:' : 'mytube:user:' + userId + ':';
}

const preferences = new Set([
  'history', 'historyPaused', 'searchHistory', 'searchHistoryPaused', 'subscriptions',
  'saved', 'saved-cards', 'dismissed', 'compact', 'autoplay', 'playbackMode',
  'playlistPlaybackMode', 'ambient', 'stable', 'volume', 'muted', 'scrollingComments'
]);

export function browserData(storage, userId) {
  const prefix = accountPrefix(userId);
  const data = {};
  for (let index = 0; index < storage.length; index++) {
    const key = storage.key(index);
    if (!key?.startsWith(prefix)) continue;
    const name = key.slice(prefix.length);
    // The admin prefix also matches every member. Only read known MyTube keys.
    if (!preferences.has(name) && !/^(bookmarks|position|posts|rating|votes):/.test(name)) continue;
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
