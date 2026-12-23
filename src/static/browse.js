import { $, data, info, feedSettings, el, icon, button, menu, menuItem, modal, copy, toast,
  storage, storagePrefix, searchHistory, search, clock } from './ui.js';
import { addChannel, refreshSubscription } from './channel.js';
import { setupNotifications } from './notifications.js';

export function setupRating(info) {
  let rating = storage.get('rating:' + info.id,0);
  function rate(type) {
    if (type) {
      rating = type === rating ? 0 : type;
      storage.set('rating:' + info.id, rating);
    }
    $('#like').ariaPressed = String(rating === 1);
    $('#dislike').ariaPressed = String(rating === -1);
    const count = (info.like_count || 0) + Number(rating === 1);
    $('#like span').textContent = count ? new Intl.NumberFormat('en-US', {notation:'compact'}).format(count) : 'Like';
    $('#like').title = count.toLocaleString('en-US') + ' likes';
  }
  $('#like').onclick = () => rate(1);
  $('#dislike').onclick = () => rate(-1);
  rate();
}

export function toggleSaved(saved, item) {
  const index = saved.indexOf(item.id);
  if (index >= 0) saved.splice(index, 1);
  else saved.push(item.id);
  storage.set('saved', saved);
  // YouNiverse samples and related lists change. Keep only the public card
  // fields needed when this remote video is missing from a later page.
  const cards = storage.get('saved-cards', []).filter(card => card?.id !== item.id);
  if (index < 0 && !item.local) {
    const { id, title, channel, channel_id, uploader_id, unknown_channel, duration, view_count, timestamp, is_short } = item;
    cards.push({ id, title, channel, channel_id, uploader_id, unknown_channel, duration, view_count, timestamp, is_short });
  }
  storage.set('saved-cards', cards);
  toast(index < 0 ? 'Saved to Watch later' : 'Removed from Watch later');
}

export function savedItems(list, saved) {
  const items = new Map(list.map(item => [item.id, item]));
  if ($('#create')) {
    for (const card of storage.get('saved-cards', [])) {
      if (typeof card?.id !== 'string' || items.has(card.id) || !/^(?:[\w-]{11}|nv:(?:[a-z]{2})?\d{1,18})$/.test(card.id)) continue;
      if (typeof card.title !== 'string' || typeof card.channel !== 'string' || !card.channel) continue;
      const thumbnail = card.id.startsWith('nv:') ? '' : 'https://i.ytimg.com/vi/' + card.id + '/mqdefault.jpg';
      items.set(card.id, {...card, local:false, url:'/watch?v=' + encodeURIComponent(card.id), thumbnail});
    }
  }
  return saved.map(id => items.get(id)).filter(Boolean);
}

export function share(item, video) {
  const link = new URL(item.url,location.origin);
  const field = el('input');
  field.type = 'url';
  field.value = link.href;
  field.readOnly = true;
  field.ariaLabel = 'Video link';
  field.onclick = () => field.select();
  const row = el('div','copy-row',field,button('Copy',() => copy(field.value),'pill blue'));
  const options = [];
  if (video) {
    const time = Math.floor(video.currentTime);
    const check = el('input');
    check.type = 'checkbox';
    check.onchange = () => {
      if (check.checked) link.searchParams.set('t',time);
      else link.searchParams.delete('t');
      field.value = link.href;
    };
    options.push(el('label','',check,' Start at ' + clock(time)));
  }
  modal('Share',row,...options);
}

export function setupTopicScroll(filters) {
  function arrows() {
    $('#topics>button:first-child').hidden = filters.scrollLeft < 2;
    $('#topics>button:last-child').hidden = filters.scrollLeft + filters.clientWidth >= filters.scrollWidth - 2;
  }
  $('#topics>button:first-child').onclick = () => filters.scrollBy(-200,0);
  $('#topics>button:last-child').onclick = () => filters.scrollBy(200,0);
  filters.onscroll = arrows;
  new ResizeObserver(arrows).observe(filters);
}

function matches(list, text) {
  const words = text.trim().toLowerCase().split(/\s+/);
  return list.filter(v => {
    const index = [v.title,v.channel,v.topic,v.id,v.uploader_id].join(' ').toLowerCase();
    return words.every(w => index.includes(w));
  });
}

export const videoLink = item => item.is_short ? '/shorts/' + item.id : item.url;
export const searchLink = url => feedSettings.tracking?.conversion ?
  url + (url.includes('?') ? '&' : '?') + 'from_search=1' : url;

export function setupHeader(list) {
  setupNotifications(refreshSubscription);
  const query = $('#query');
  const suggestions = $('#suggestions');
  function closeSearch() {
    suggestions.hidden = true;
    $('header').classList.remove('searching');
    query.blur();
  }
  query.oninput = () => {
    const text = query.value.trim();
    const term = text.toLowerCase();
    const recent = searchHistory.recent.filter(q => q.toLowerCase().includes(term)).slice(0, text ? 3 : 7);
    const results = text ? matches(list, text).slice(0,7) : [];
    suggestions.replaceChildren(...recent.map(q => {
      const item = button(q, () => {
        query.value = q;
        $('#search').requestSubmit();
      }, 'menu-item', icon('history'), el('span', '', q));
      item.title = q;
      item.type = 'button';
      return item;
    }));
    suggestions.append(...results.map(v => menuItem('search',v.title,searchLink(videoLink(v)))));
    if ($('#create') && !results.length && /^(?:[a-zA-Z0-9_-]{11}|(?:nv:)?[a-z]{2}\d{1,18})$/.test(text)) {
      suggestions.append(menuItem('download','Download and watch ' + text, searchLink('/watch?v=' + text)));
    }
    if (recent.length) suggestions.append(menuItem('settings', 'Manage search history', '/settings/search#search-history'));
    suggestions.hidden = !suggestions.childElementCount;
  };
  query.onfocus = query.oninput;
  window.addEventListener('storage', event => {
    if (suggestions.hidden || (event.key && event.key !== storagePrefix + 'searchHistory')) return;
    if (suggestions.contains(document.activeElement)) query.focus();
    else query.oninput();
  });
  window.addEventListener('pageshow', event => {
    if (event.persisted && !suggestions.hidden) query.oninput();
  });
  query.onkeydown = event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      closeSearch();
    }
    if (event.key === 'ArrowDown' && !suggestions.hidden) {
      event.preventDefault();
      suggestions.firstElementChild.focus();
    }
  };
  suggestions.onkeydown = event => {
    if (event.key === 'Escape') {
      query.focus();
      suggestions.hidden = true;
    } else if (event.key === 'ArrowDown') event.target.nextElementSibling?.focus();
    else if (event.key === 'ArrowUp') (event.target.previousElementSibling || query).focus();
    else return;
    event.preventDefault();
  };
  $('#search').onsubmit = e => {
    if (!query.value.trim()) {
      e.preventDefault();
      return query.focus();
    }
    searchHistory.record(query.value);
    closeSearch();
  };
  $('#mobile-search').onclick = search;
  $('#back').onclick = closeSearch;
  document.addEventListener('pointerdown', e => {
    if (!e.target.closest('.search-group')) closeSearch();
  });
  $('#voice').onclick = () => {
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) return toast('Voice search is unavailable in this browser');
    const speech = new Recognition();
    speech.onresult = e => {
      query.value = e.results[0][0].transcript;
      $('#search').requestSubmit();
    };
    speech.onstart = () => toast('Listening…');
    speech.onerror = () => toast('Voice search unavailable. Check microphone access.');
    speech.start();
  };

  // Load the full library only when a viewer opens one of these controls.
  let choices;
  async function withLibrary(action) {
    choices ??= fetch('/library/choices', {mode:'same-origin', redirect:'error'}).then(async response => {
      if (!response.ok) throw new Error();
      const known = new Set(list.map(item => item.id));
      const { videos } = await response.json();
      for (const item of videos) {
        if (!known.has(item.id)) list.push(item);
      }
      return videos;
    });
    let videos;
    try {
      videos = await choices;
    } catch {
      choices = null;
      toast('Couldn’t open the full library. Reload to check your access.');
      return;
    }
    action(videos);
  }
  if (info || $('#search-results, #shorts')) query.addEventListener('focus', () => withLibrary(() => {
    if (document.activeElement === query) query.oninput();
  }), {once:true});
  return withLibrary;
}

if (!info) {
  setupHeader(data.videos?.slice() ?? []);
  $('#account').onclick = () => menu($('#account'), $('#account-options').content.cloneNode(true));
}

$('#create')?.addEventListener('click', () => {
  const input = el('input');
  input.type = 'file';
  input.accept = 'video/*';
  input.onchange = () => {
    if (!input.files[0]) return;
    const url = URL.createObjectURL(input.files[0]);
    const preview = el('video');
    preview.src = url;
    preview.controls = true;
    preview.style.width = '100%';
    $('#video')?.pause();
    modal(input.files[0].name,preview);
    $('#dialog').addEventListener('close', () => { preview.pause(); URL.revokeObjectURL(url); },{once:true});
  };
  const form = $('#add-video').content.firstElementChild.cloneNode(true);
  modal('Create', form, el('div', 'create-options',
    menuItem('users', 'Add a channel', addChannel),
    menuItem('save', 'Open a playlist', '/playlist'),
    menuItem('play', 'Preview a local video', () => input.click())));
  form.querySelector('input').focus();
});

export async function addToPlaylist(item) {
  const body = el('div', '', 'Loading playlists…');
  modal('Save to playlist', body);
  try {
    const response = await fetch('/playlists/mine', {mode:'same-origin', redirect:'error'});
    if (!response.ok) throw new Error();
    const { playlists } = await response.json();
    body.replaceChildren(...playlists.map(list => menuItem('save',list.title,async event => {
      const control = event.currentTarget;
      control.disabled = true;
      try {
        const response = await fetch('/playlists/' + list.id + '/edit', {
          method:'POST', mode:'same-origin', redirect:'error',
          headers: {'X-CSRF-Token':document.body.dataset.csrf, 'X-MyTube':'playlist'},
          body:new URLSearchParams({action:'add', video_id:item.id})
        });
        if (!response.ok) throw new Error();
        if (body.isConnected) $('#dialog').close();
        toast('Saved to ' + list.title);
      } catch {
        control.disabled = false;
        body.append(el('p','','Couldn’t add this video. Check your library access.'));
      }
    })), menuItem('plus','New playlist','/playlist?new=1&video=' + encodeURIComponent(item.id)));
  } catch {
    body.textContent = 'Couldn’t load playlists. Reload to check your connection.';
  }
}
