export function createSponsorBlock(video, button, seek, storage) {
  let enabled = storage.get('sponsorBlock', true) === true;
  let segments = [];
  let request;

  function skipTarget() {
    const {currentTime, duration} = video;
    if (!enabled || video.ended || video.error || !Number.isFinite(duration)) return;
    // WebM seeks can land just short of a boundary. Combine overlapping sponsors in start order.
    let target = currentTime;
    for (const segment of segments) {
      if (segment.start > target + .002) break;
      if (segment.duration && Math.abs(segment.duration - duration) > 1) continue;
      if (segment.end <= duration + 1) target = Math.max(target, Math.min(segment.end, duration));
    }
    if (target > currentTime + .002) return target;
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
      const response = await fetch(button.dataset.url, {signal, mode:'same-origin', redirect:'error'});
      if (!response.ok) return;
      const result = await response.json();
      if (!signal.aborted && Array.isArray(result.segments)) segments = result.segments;
    } catch {
      // A missing connection must not interrupt local playback.
    } finally {
      if (!signal.aborted) request = null;
    }
    update();
  }

  button.onclick = () => {
    const target = skipTarget();
    if (target) seek(target);
    update();
  };
  for (const event of ['timeupdate', 'seeking', 'seeked', 'durationchange', 'ended', 'error', 'emptied']) {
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
      update();
    }
  };
}
