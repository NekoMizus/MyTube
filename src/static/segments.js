// Accept seconds, m:ss or h:mm:ss, with optional millisecond precision.
export function parseTime(text) {
  const parts = text.trim().split(':');
  if (parts.length > 3 || !/^\d+(?:\.\d{1,3})?$/.test(parts.at(-1)) ||
      parts.slice(0, -1).some(part => !/^\d+$/.test(part)) ||
      parts.slice(1).some(part => Number(part) >= 60)) return NaN;
  return parts.reduce((time, part) => time * 60 + Number(part), 0);
}

export function validRange(start, end, duration) {
  return Number.isFinite(duration) && start >= 0 && end <= duration && end - start >= .1 - 1e-6;
}

export function createSegmentLoop(video, seek, changed) {
  let range = null;
  let timer;

  // timeupdate can be several frames late. Schedule the boundary too, and
  // recheck media time there in case playback stalled or the speed changed.
  function check() {
    clearTimeout(timer);
    if (!range || video.paused || video.seeking || video.ended || video.readyState < 3) return;
    const left = range.end - video.currentTime;
    if (left <= 0 || video.currentTime < range.start - .002) {
      seek(range.start);
    } else if (video.playbackRate > 0) {
      timer = setTimeout(check, Math.max(10, left * 1000 / video.playbackRate));
    }
  }
  for (const event of ['playing','seeked','ratechange','timeupdate']) video.addEventListener(event, check);
  for (const event of ['seeking','waiting','pause','ended','error','emptied']) {
    video.addEventListener(event, () => clearTimeout(timer));
  }
  video.addEventListener('durationchange', () => {
    if (range && Number.isFinite(video.duration) && range.end > video.duration) clear();
  });

  function clear() {
    if (!range) return;
    range = null;
    clearTimeout(timer);
    changed(null);
  }

  return {
    get range() { return range; },
    set(start, end) {
      if (!validRange(start, end, video.duration)) return false;
      range = {start, end};
      changed(range);
      seek(start);
      return true;
    },
    clear
  };
}
