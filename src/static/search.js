import { api } from './client.js';
import { $, data, el, button, feedSettings, storage, storagePrefix } from './ui.js';
import { videoCard } from './cards.js';
import { setupLoadMore } from './pagination.js';
import { setupSearchTabs } from './search-tabs.js';

const query = $('#query').defaultValue;
const results = new Map([['local', data.videos]]);
const saved = storage.get('saved', []);

function searchCard({channel, downloaded, ...item}) {
  return {...item, url:'/watch?v=' + encodeURIComponent(item.id), local:downloaded, channel:channel.name,
    channel_id:channel.id, uploader_id:channel.handle, avatar:channel.avatar, channel_is_verified:channel.verified};
}

function cards(items) {
  return items.map(item => videoCard(item, saved, 'search', render));
}

function render() {
  for (const [source, videos] of results) {
    $('#results-' + source + ' .result-list').replaceChildren(...cards(videos));
  }
}
render();

const offer = $('#search-video-id');
if (offer && /^(?:[a-zA-Z0-9_-]{11}|(?:nv:)?(?:[a-z]{2})?\d{1,18})$/.test(query)) offer.value = query;

const more = $('#more-local');
const setNextPage = more && setupLoadMore(more, feedSettings.infinite_scroll);
if (more) setNextPage(loadLocal);

async function loadLocal(manual) {
  more.disabled = true;
  more.textContent = 'Loading…';
  try {
    const params = new URLSearchParams({q:query, offset:data.videos.length});
    const response = await api('/search?' + params);
    if (!response.ok) throw new Error();
    const page = await response.json();
    const videos = page.items.map(searchCard);
    const rows = cards(videos);
    data.videos.push(...videos);
    $('#results-local .result-list').append(...rows);
    setNextPage(page.pagination.more ? loadLocal : null);
    more.textContent = 'Show more local results';
    if (manual) rows[0]?.querySelector('.title').focus({preventScroll:true});
  } catch {
    more.textContent = 'Couldn’t load more. Try again';
  } finally {
    more.disabled = false;
  }
}

async function showSource(source, label) {
  const panel = $('#results-' + source);
  const status = panel.querySelector('[role=status]');
  status.textContent = 'Searching ' + label + '…';
  panel.ariaBusy = 'true';
  try {
    const response = await api('/search/' + source, {method:'POST', json:{q:query}});
    if (!response.ok) throw new Error();
    const videos = (await response.json()).items.map(searchCard);
    panel.querySelector('.result-list').replaceChildren(...cards(videos));
    results.set(source, videos);
    status.textContent = videos.length ? '' : 'No results on ' + label + '.';
  } catch {
    status.replaceChildren(el('p', '', 'Couldn’t search ' + label + '.'),
      button('Try again', () => showSource(source, label), 'pill'));
  } finally {
    panel.ariaBusy = 'false';
  }
}

const tabs = [...document.querySelectorAll('#search-results [role=tab]')];
if (tabs.length) {
  setupSearchTabs(tabs, showSource, new URLSearchParams(location.search).get('source'));
  $('#search').addEventListener('formdata', event => {
    const active = tabs.find(tab => tab.ariaSelected === 'true');
    if (active !== tabs[0]) event.formData.set('source', active.dataset.source);
  });
}
for (const control of document.querySelectorAll('#search-results .collapse')) {
  const section = document.getElementById(control.getAttribute('aria-controls'));
  const list = control.parentElement.querySelector('[role=tablist]');
  control.onclick = () => {
    section.hidden = !section.hidden;
    if (list) list.hidden = section.hidden;
    control.ariaExpanded = String(!section.hidden);
    control.ariaLabel = (section.hidden ? 'Expand ' : 'Collapse ') + control.dataset.section + ' results';
  };
}

function refreshSaved() {
  saved.splice(0, saved.length, ...storage.get('saved', []));
  render();
}
window.addEventListener('pageshow', event => { if (event.persisted) refreshSaved(); });
window.addEventListener('storage', event => {
  if (event.key === storagePrefix + 'saved') refreshSaved();
});
