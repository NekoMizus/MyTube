import { api } from './client.js';
export function createSponsorBlock(video, button, seek, storage, drawTicks) {
  let enabled = storage.get('sponsorBlock', true) === true;
  let segments = [];
  let ranges = [];
  let request;

  function rebuild() {
    const {duration} = video;
    ranges = [];
    if (enabled && !video.error && Number.isFinite(duration) && duration > 0) {
      // Use the same merged sponsors for the timeline and the skip button.
      for (const segment of segments) {
        if (segment.duration && Math.abs(segment.duration - duration) > 1) continue;
        if (segment.start >= duration || segment.end > duration + 1) continue;
        const end = Math.min(segment.end, duration);
        const last = ranges.at(-1);
        if (last && segment.start <= last.end + .002) last.end = Math.max(last.end, end);
        else ranges.push({start:segment.start, end});
      }
    }
    drawTicks(ranges.map(range => 100 * range.start / duration));
    update();
  }

  function skipTarget() {
    if (video.ended) return;
    // WebM seeks can land just short of a boundary.
    const time = video.currentTime + .002;
    return ranges.find(range => range.start <= time && time < range.end)?.end;
  }

  function update() {
    const hidden = !skipTarget();
    if (hidden === button.hidden) return;
    if (hidden && button.matches(':focus')) video.parentElement.focus({preventScroll:true});
    button.hidden = hidden;
  }

  async function load() {
    if (!enabled || request || segments.length) return;
    request = new AbortController();
    const {signal} = request;
    try {
      const response = await api('/videos/' + encodeURIComponent(button.dataset.videoId) + '/sponsors', {signal});
      if (!response.ok) return;
      const result = await response.json();
      if (!signal.aborted && Array.isArray(result.segments)) segments = result.segments;
    } catch {
      // A missing connection must not interrupt local playback.
    } finally {
      if (!signal.aborted) request = null;
    }
    rebuild();
  }

  button.onclick = () => {
    const target = skipTarget();
    if (target) seek(target);
    update();
  };
  for (const event of ['durationchange', 'error', 'emptied']) video.addEventListener(event, rebuild);
  for (const event of ['timeupdate', 'seeking', 'seeked', 'ended']) {
    video.addEventListener(event, update);
  }
  load();
  return {
    get enabled() { return enabled; },
    setEnabled(value) {
      enabled = value;
      storage.set('sponsorBlock', value);
      if (enabled) load();
      else {
        request?.abort();
        request = null;
      }
      rebuild();
    }
  };
}
