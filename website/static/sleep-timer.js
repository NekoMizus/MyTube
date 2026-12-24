export const maxMinutes = 24 * 60;

export function createSleepTimer(video, {key, update, onExpire, events = window, now = () => performance.now()}) {
  let remainingMs = 0;
  let deadline = null;
  let alarm;
  let expired = false;

  function clearAlarm() {
    clearTimeout(alarm);
    deadline = null;
  }

  // Measure real playing time. Timeline jumps and playback speed don't affect it.
  function sample() {
    if (deadline === null) return;
    const previous = Math.ceil(remainingMs / 1000);
    remainingMs = Math.max(0, deadline - now());
    const seconds = Math.ceil(remainingMs / 1000);
    if (seconds !== previous) update(seconds);
    if (!remainingMs) {
      clearAlarm();
      expired = true;
      video.pause();
      onExpire();
    }
  }

  function suspend() {
    sample();
    clearAlarm();
  }

  function resume() {
    if (!remainingMs || deadline !== null || video.paused || video.seeking ||
        video.ended || video.error || video.readyState < 3) return;
    deadline = now() + remainingMs;
    alarm = setTimeout(sample, Math.ceil(remainingMs));
  }

  function reset(ms) {
    clearAlarm();
    expired = false;
    remainingMs = ms;
    update(Math.ceil(ms / 1000));
    resume();
  }

  video.addEventListener('play', () => { expired = false; });
  video.addEventListener('playing', resume);
  video.addEventListener('seeked', resume);
  video.addEventListener('timeupdate', sample);
  for (const name of ['pause', 'waiting', 'seeking', 'ended', 'emptied', 'error']) {
    video.addEventListener(name, suspend);
  }

  // Autoplay opens another page. Hand off only the unused time in this tab.
  events.addEventListener('pagehide', () => {
    suspend();
    if (!remainingMs) return;
    try { events.sessionStorage.setItem(key, String(remainingMs)); }
    catch { /* Storage can be blocked. The current player still works. */ }
  });
  function restore() {
    let ms = 0;
    try {
      ms = Number(events.sessionStorage.getItem(key));
      events.sessionStorage.removeItem(key);
    } catch { /* No timer to restore. */ }
    reset(ms > 0 && ms <= maxMinutes * 60000 ? ms : 0);
  }
  events.addEventListener('pageshow', event => { if (event.persisted) restore(); });
  restore();

  return {
    get expired() { return expired; },
    setMinutes(minutes) {
      if (Number.isInteger(minutes) && minutes >= 0 && minutes <= maxMinutes) reset(minutes * 60000);
    }
  };
}
