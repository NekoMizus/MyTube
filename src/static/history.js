// Read on each play so changes in another tab apply to already-open players.
export function createWatchHistory(storage) {
  return {
    get recent() { return storage.get('history', []); },
    get paused() { return storage.get('historyPaused', false) === true; },
    set paused(value) { storage.set('historyPaused', value); },
    record(id) {
      if (this.paused) return;
      const recent = this.recent;
      if (recent[0] !== id) storage.set('history', [id, ...recent.filter(key => key !== id)]);
    },
    remove(id) {
      storage.set('history', this.recent.filter(key => key !== id));
    },
    clear() {
      storage.set('history', []);
    }
  };
}
