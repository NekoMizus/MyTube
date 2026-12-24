// No cookies, server-rendered data, local storage or MyTube JavaScript required.
const $ = selector => document.querySelector(selector);
const status = $('[role=status]');
const player = $('video');
let base, token, scopes, nextPage, signedIn;
let browsing, watching;
let recent = [];

async function api(path, signal, data) {
  const headers = token ? {Authorization:'Bearer ' + token} : {};
  if (data) headers['Content-Type'] = 'application/json';
  const response = await fetch(base + path, {
    headers, signal, credentials:'omit', redirect:'error',
    method:data ? 'POST' : 'GET', body:data ? JSON.stringify(data) : undefined
  });
  if (response.status === 204) return;
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(result.error.message);
    error.status = response.status;
    throw error;
  }
  return result;
}

function showError(error) {
  if (error.name !== 'AbortError') status.textContent = error.message;
}

function switchMethod() {
  const account = $('#method').value === 'session';
  $('#scoped').hidden = $('#token').disabled = account;
  $('#account').hidden = $('#username').disabled = $('#password').disabled = !account;
  $('#token').value = $('#password').value = '';
  $('#connect button').textContent = account ? 'Sign in' : 'Connect';
  status.textContent = '';
}
$('#method').onchange = switchMethod;
switchMethod();

$('#connect').onsubmit = async event => {
  event.preventDefault();
  const button = $('#connect button');
  if (button.disabled) return;
  try {
    const server = new URL($('#server').value);
    if (server.username || server.password || (server.protocol !== 'https:' &&
        !(server.protocol === 'http:' && ['localhost','127.0.0.1','[::1]'].includes(server.hostname)))) {
      throw new Error('Use HTTPS or a local development server.');
    }
    button.disabled = $('#method').disabled = true;
    base = server.origin + server.pathname.replace(/\/$/, '') + '/api/v1';
    if ($('#method').value === 'session') {
      const auth = await api('/auth/login', undefined, {
        username:$('#username').value, password:$('#password').value, device:'Example web client'
      });
      token = auth.token;
      signedIn = true;
    } else {
      token = $('#token').value.trim();
    }
    const me = await api('/me');
    scopes = me.scopes;
    $('#token').value = '';
    $('#connect').hidden = true;
    $('#disconnect').hidden = false;
    if (signedIn) $('#disconnect').textContent = 'Sign out';
    if (!scopes.includes('library:read')) {
      status.textContent = 'Your account doesn’t have library access.';
      return;
    }
    $('#search').hidden = false;
    if (scopes.includes('search:remote')) {
      $('#provider').add(new Option('YouTube', 'youtube'));
      $('#provider').add(new Option('Nico', 'nico'));
    }
    browse();
  } catch (error) {
    if (signedIn) {
      $('#connect').hidden = true;
      $('#disconnect').hidden = false;
      $('#disconnect').textContent = 'Sign out';
      status.textContent = 'Signed in but unable to load your account. Sign out and try again.';
      return;
    }
    token = '';
    status.textContent = error.message + ' Check the server, credentials and allowed origins.';
  } finally {
    $('#password').value = '';
    button.disabled = $('#method').disabled = false;
  }
};
$('#disconnect').onclick = async () => {
  if (signedIn) {
    $('#disconnect').disabled = true;
    try {
      await api('/auth/logout', undefined, {});
    } catch (error) {
      if (error.status !== 401) {
        status.textContent = 'Could not confirm sign-out. Retry or end this session from MyTube settings.';
        $('#disconnect').disabled = false;
        return;
      }
    }
  }
  token = '';
  location.reload();
};
$('#search').onsubmit = event => {
  event.preventDefault();
  browse();
};

function card(item) {
  const button = document.createElement('button');
  const cover = document.createElement('span');
  cover.textContent = '▶';
  if (item.thumbnail) {
    const image = new Image();
    image.alt = '';
    image.loading = 'lazy';
    image.onerror = () => image.remove();
    image.src = new URL(item.thumbnail, base);
    cover.replaceChildren(image);
  }
  const title = document.createElement('strong');
  title.textContent = item.title;
  const detail = document.createElement('small');
  const allowed = scopes.includes('downloads:write');
  detail.textContent = (item.channel.name || item.provider) + (item.downloaded ? '' :
    allowed ? ' · Download and play' : ' · Not downloaded');
  button.append(cover, title, detail);
  button.disabled = !item.downloaded && !allowed;
  button.onclick = () => watch(item).catch(showError);
  return button;
}

function browse(showRecent = false) {
  browsing?.abort();
  browsing = new AbortController();
  const {signal} = browsing;
  const provider = $('#provider').value;
  const q = $('#query').value.trim();
  const cards = $('#videos');
  cards.replaceChildren();
  $('#more').hidden = true;
  if (!showRecent && provider && !q) {
    status.textContent = 'Enter a search term.';
    return;
  }
  nextPage = async () => {
    $('#more').disabled = true;
    status.textContent = 'Searching…';
    try {
      if (showRecent) {
        const {items} = await api('/library/resolve', signal, {ids:recent});
        if (signal.aborted) return;
        cards.append(...items.flatMap(item => item.video ? [card(item.video)] : []));
        status.textContent = cards.childElementCount ? 'Recently played in this tab' : 'No recent videos available.';
        return;
      }
      const params = new URLSearchParams({offset:cards.childElementCount});
      if (q) params.set('q', q);
      const result = provider ? await api('/search/' + provider, signal, {q}) :
        await api((q ? '/search?' : '/videos?') + params, signal);
      if (signal.aborted) return;
      cards.append(...result.items.map(card));
      $('#more').hidden = !result.pagination?.more;
      status.textContent = cards.childElementCount ? '' : 'No videos found.';
    } catch (error) {
      showError(error);
    } finally {
      if (!signal.aborted) $('#more').disabled = false;
    }
  };
  nextPage();
}
$('#more').onclick = () => nextPage();
$('#recent').onclick = () => browse(true);

async function watch(item) {
  watching?.abort();
  watching = new AbortController();
  const {signal} = watching;
  player.pause();
  $('#player').hidden = true;
  if (!item.downloaded) {
    status.textContent = 'Requesting video…';
    const request = await api('/downloads', signal, {kind:'video', video_id:item.id});
    while (!request.cached) {
      const job = await api('/jobs/' + request.id, signal);
      if (job.state === 'failed') throw new Error(job.error.message);
      if (job.downloaded || job.state === 'done') break;
      status.textContent = job.state === 'queued' ? 'Waiting in the download queue…' : 'Downloading video…';
      await new Promise(resolve => setTimeout(resolve, 2000));
    }
  }
  const path = '/videos/' + encodeURIComponent(item.id) + '/playback';
  async function play(position) {
    const media = await api(path, signal);
    if (signal.aborted) return;
    if (!media.sources.length) throw new Error('No playable video available.');
    player.replaceChildren();
    player.src = new URL(media.sources[0].url, base);
    player.onplaying = () => {
      if (signal.aborted) return;
      recent = [media.id, ...recent.filter(id => id !== media.id)].slice(0, 100);
      $('#recent').hidden = false;
      player.onplaying = null;
    };
    for (const caption of media.tracks) {
      const track = document.createElement('track');
      track.kind = 'subtitles';
      track.srclang = track.label = caption.lang;
      track.src = new URL(caption.url, base);
      player.append(track);
    }
    const expires = Date.now() + media.expires_in * 1000;
    player.onerror = () => {
      if (Date.now() >= expires - 5000) play(player.currentTime).catch(showError);
      else status.textContent = 'Playback failed. Check the file or reconnect.';
    };
    $('#player').hidden = false;
    $('#player h1').textContent = item.title;
    status.textContent = '';
    if (position) player.currentTime = position;
    window.scrollTo(0, 0);
    await player.play().catch(() => {}); // A browser may require a second tap.
  }
  await play(0);
}
