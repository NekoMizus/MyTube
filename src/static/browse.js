import { $, feedSettings, el, button, menuItem, modal, copy, toast, storage, search, clock } from './ui.js';
import { addChannel } from './channel.js';

export function toggleList(collection, key, value) {
  const index = collection.indexOf(value);
  if (index >= 0) collection.splice(index,1);
  else collection.push(value);
  storage.set(key,collection);
  return index === -1;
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

export function matches(list, text) {
  const words = text.trim().toLowerCase().split(/\s+/);
  return list.filter(v => {
    const index = [v.title,v.channel,v.topic,v.id,v.uploader_id].join(' ').toLowerCase();
    return words.every(w => index.includes(w));
  });
}

export const searchLink = url => feedSettings.tracking?.conversion ? url + '&from_search=1' : url;

export function setupHeader(list, onSearch) {
  const query = $('#query');
  const suggestions = $('#suggestions');
  function closeSearch() {
    suggestions.hidden = true;
    $('header').classList.remove('searching');
    query.blur();
  }
  query.oninput = () => {
    const text = query.value.trim();
    const results = text ? matches(list, text).slice(0,7) : [];
    suggestions.replaceChildren(...results.map(v => menuItem('search',v.title,searchLink(v.url))));
    if ($('#create') && !results.length && /^(?:[a-zA-Z0-9_-]{11}|(?:nv:)?[a-z]{2}\d{1,18})$/.test(text)) {
      suggestions.append(menuItem('download','Download and watch ' + text, searchLink('/watch?v=' + text)));
    }
    suggestions.hidden = !suggestions.childElementCount;
  };
  query.onfocus = query.oninput;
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
    if (!query.value.trim() || onSearch) e.preventDefault();
    if (!query.value.trim()) return query.focus();
    closeSearch();
    if (onSearch) onSearch(matches(list, query.value).map(item => ({...item, url:searchLink(item.url)})));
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
