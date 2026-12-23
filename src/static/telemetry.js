export function sampleId() {
  // randomUUID requires a secure context. Some libraries run on a local network over HTTP.
  if (crypto.randomUUID) return crypto.randomUUID();
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('');
}

export function periods(date) {
  return {time:Math.floor(date.getHours() / 4), weekday:date.getDay(), season:Math.floor(date.getMonth() / 3)};
}

export function sentiment(text, lexicon) {
  const tokens = text.toLowerCase().replaceAll('’', "'").match(/[\p{L}\p{N}_']+|[^\w\s]/gu) || [];
  let score = 0, total = 0, negative = false;
  for (const token of tokens) {
    const value = Number(lexicon.positive.includes(token)) - Number(lexicon.negative.includes(token));
    score += negative ? -value : value;
    total += Math.abs(value);
    negative = lexicon.negation.includes(token);
  }
  return Math.round(100 * score / Math.max(total, 1));
}

export function completion(video) {
  if (!Number.isFinite(video.duration) || video.duration <= 0) return;
  let played = 0;
  for (let i = 0; i < video.played.length; i++) played += video.played.end(i) - video.played.start(i);
  return {percent:Math.min(100, Math.round(100 * played / video.duration)),
    meaningful:played >= Math.min(30, video.duration / 2)};
}

export function track(video, data, settings, storage, signal) {
  const grants = settings.tracking;
  if (!grants || !Object.keys(grants).length) return;
  const id = data.video.id;
  const url = new URL(location.href);
  const search = grants.conversion && url.searchParams.get('from_search') === '1';
  if (search) {
    url.searchParams.delete('from_search');
    history.replaceState(null, '', url);
  }
  const playlist = grants.playlist_frequency && data.playlist && url.searchParams.get('list');
  const saved = grants.resumes && storage.get('position:' + id, 0);
  const progress = ['completion', 'emerging', 'fatigue', 'audience'].filter(key => grants[key]);
  let stopped = false;
  function send(sample, values) {
    if (stopped) return;
    const signals = {};
    for (const [key, value] of Object.entries(values)) {
      if (grants[key]) signals[key] = {revision:grants[key], value};
    }
    if (!Object.keys(signals).length) return;
    const payload = {sample, video:id, signals};
    if (signals.playlist_frequency) payload.playlist = playlist;
    fetch('/settings/telemetry', {
      method:'POST', mode:'same-origin', redirect:'error', keepalive:true,
      headers:{'X-CSRF-Token':document.body.dataset.csrf, 'Content-Type':'application/json'},
      body:JSON.stringify(payload)
    }).then(response => {
      if ([401, 403].includes(response.status)) stopped = true;
    }).catch(() => {}); // Never interrupt playback or retry an old sample.
  }

  if (grants.sentiment) {
    document.addEventListener('local-comment', ({detail}) => {
      send(detail.id, {sentiment:detail.text ? sentiment(detail.text, settings.lexicon) : null});
    }, {signal});
  }

  video.addEventListener('playing', () => {
    const sample = sampleId();
    const values = periods(new Date());
    if (saved > 0 && video.currentTime > 0) values.resumes = 1;
    if (playlist) values.playlist_frequency = 1;
    for (const key of progress) values[key] = 0;
    send(sample, values);
    if (!progress.length && !search) return;
    let last = 0, converted = false;
    function update(event) {
      if (stopped) return;
      const watched = completion(video);
      if (!watched) return;
      const signals = {};
      if (search && !converted && watched.meaningful) {
        signals.conversion = 1;
        converted = true;
      }
      if (watched.percent > last && (event.type !== 'timeupdate' || watched.percent >= last + 10)) {
        last = watched.percent;
        for (const key of progress) signals[key] = last;
      }
      send(sample, signals);
    }
    for (const event of ['timeupdate', 'pause', 'ended']) video.addEventListener(event, update, {signal});
    window.addEventListener('pagehide', update, {signal});
  }, {once:true, signal});
}
