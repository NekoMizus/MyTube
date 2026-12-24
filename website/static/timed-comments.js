import { api } from './client.js';
// Use the same timestamps for clickable links and scrolling comments. Skip URLs as a unit.
export function* proseTokens(text) {
  const pattern = /https?:\/\/[^\s\]]+|(?<!\d:)\b\d+(?::[0-5]\d){1,2}\b(?!:\d)/g;
  for (const {0:token, index} of text.matchAll(pattern)) {
    const time = token.startsWith('http') ? null : token.split(':').reduce((sum, x) => sum * 60 + Number(x), 0);
    if (time === null || Number.isFinite(time)) yield {token, index, time};
  }
}

function clean(text) {
  return text.replace(/\s+/g, ' ').trim();
}

export function* timedComments(rows) {
  for (const row of rows) {
    const text = row.text;
    if (typeof text !== 'string' || !text.trim()) continue;
    // A Nico message may itself mention a different point in the video.
    if (Number.isFinite(row.playback_time) && row.playback_time >= 0) {
      yield [row.playback_time, clean(text)];
      continue;
    }
    const stamps = Array.from(proseTokens(text)).filter(mark => mark.time !== null);
    if (!stamps.length) continue;
    const parts = [];
    let start = 0;
    for (const mark of stamps) {
      parts.push(text.slice(start, mark.index).replace(/[[(]\s*$/, ''));
      start = mark.index + mark.token.length;
      if (text[start] === ')' || text[start] === ']') start++;
    }
    parts.push(text.slice(start));
    // Also handle lists written as “Intro 0:00, Chorus 1:20”.
    const trailing = parts[0].trim() && !parts.at(-1).trim();
    for (const [index, mark] of stamps.entries()) {
      const prefix = !trailing && !index ? parts[0] : '';
      const part = parts[trailing ? index : index + 1];
      const body = clean(prefix + ' ' + part).replace(/^[-–—:|,]\s*|\s*[-–—|,]$/g, '');
      if (body) yield [mark.time, body];
    }
  }
}

const travelTime = 6;

export function firstVisible(cues, time) {
  let low = 0, high = cues.length;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (cues[middle][0] <= time - travelTime) low = middle + 1;
    else high = middle;
  }
  return low;
}

export function createScrollingComments(video, layer, toggle, storage, data, feedback) {
  let enabled = storage.get('scrollingComments', false) === true;
  let rows = [], comments = [], chat = [], cues = [], active = [], lanes = [];
  let frame, cursor, width, lineHeight;
  let request, chatPage = -1;

  function enter([start, text]) {
    if (lanes.every(last => last && start < last.clear)) return;
    const node = document.createElement('span');
    node.dir = 'auto';
    node.textContent = text;
    layer.append(node);
    const size = node.offsetWidth;
    const speed = (width + size) / travelTime;
    const gap = (size + 16) / speed;
    // Leave space at both edges. Longer messages move faster and can catch shorter ones.
    const lane = lanes.findIndex(last => !last || start >= last.clear && start >= last.start + gap);
    if (lane < 0) return node.remove();
    lanes[lane] = {start, clear:start + gap};
    node.style.top = lane * lineHeight + 'px';
    active.push({node, start, speed});
  }

  function draw() {
    frame = null;
    if (!enabled || !video.readyState || video.ended || video.seeking || video.error || !cues.length) return;
    const time = video.currentTime;
    // Background tabs may resume many minutes past the last animation frame.
    if (cues[cursor]?.[0] <= time - travelTime) cursor = firstVisible(cues, time);
    while (cursor < cues.length && cues[cursor][0] <= time) enter(cues[cursor++]);
    for (let i = active.length - 1; i >= 0; i--) {
      const {node, start, speed} = active[i];
      if (time - start >= travelTime) {
        node.remove();
        active.splice(i, 1);
      } else {
        node.style.transform = 'translateX(' + (width - (time - start) * speed) + 'px)';
      }
    }
    if (!video.paused && (active.length || cues[cursor]?.[0] < time + 0.6)) {
      frame = requestAnimationFrame(draw);
    }
  }

  function reset() {
    cancelAnimationFrame(frame);
    frame = null;
    layer.replaceChildren();
    active = [];
    if (!enabled || !cues.length || video.seeking) return;
    width = layer.clientWidth;
    lineHeight = parseFloat(getComputedStyle(layer).lineHeight) || 24;
    lanes = Array(Math.floor(layer.clientHeight / lineHeight)).fill(null);
    cursor = firstVisible(cues, video.currentTime);
    draw();
  }

  function rebuild() {
    cues = comments.concat(chat).sort((a,b) => a[0] - b[0]);
    reset();
  }

  async function loadChat() {
    if (!enabled || !data.chat_url || !video.readyState || video.seeking) return;
    // Overlap two-minute windows so the next page can load while the previous one plays.
    const page = Math.floor(video.currentTime / 90);
    if (chatPage === page) return;
    chatPage = page;
    request?.abort();
    request = new AbortController();
    const {signal} = request;
    try {
      const start = Math.max(0, page * 90 - travelTime);
      const response = await api('/videos/' + encodeURIComponent(data.video.id) + '/chat?start=' + start, {signal});
      if (!response.ok) throw new Error();
      const result = await response.json();
      if (signal.aborted || String(result.user) !== document.body.dataset.user) return;
      chat = result.items.map(({time, text}) => [time, text]);
      rebuild();
    } catch {
      if (!signal.aborted) feedback('Chat replay unavailable');
    }
  }

  function update(nextRows) {
    rows = nextRows;
    toggle.ariaPressed = String(enabled);
    layer.hidden = !enabled;
    if (enabled) {
      comments = Array.from(timedComments(rows));
      loadChat();
    } else {
      request?.abort();
      chatPage = -1;
      comments = chat = [];
    }
    rebuild();
  }

  toggle.onclick = () => {
    enabled = !enabled;
    storage.set('scrollingComments', enabled);
    update(rows);
    if (!enabled) feedback('Scrolling comments off');
    else feedback(cues.length || data.chat_url ? 'Scrolling comments on' : 'No timed comments saved');
  };
  for (const event of ['loadedmetadata', 'seeking', 'seeked', 'ended', 'emptied', 'error']) {
    video.addEventListener(event, () => {
      reset();
      loadChat();
    });
  }
  for (const event of ['playing', 'timeupdate']) {
    video.addEventListener(event, () => {
      loadChat();
      if (frame === null) draw();
    });
  }
  new ResizeObserver(reset).observe(layer);
  return update;
}
