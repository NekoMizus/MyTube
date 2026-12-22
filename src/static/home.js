import { hasHidden, hideOptions, homeSuggestions, restore } from './discovery.js';
import { addScore } from './score.js';
import { $, data, el, icon, button, clock, compact, ago, menuItem, menu, modal, storage, storagePrefix, search } from './ui.js';
import { matches, searchLink, setupHeader, setupTopicScroll, share, toggleSaved, savedItems, addToPlaylist } from './browse.js';
import { addChannel, discoverChannel, channelKey, channelUrl, isSubscribed, showProfile } from './channel.js';

const { videos } = data;
const params = new URLSearchParams(location.search);
const query = params.get('q')?.trim();
const sidebar = $('#sidebar');
const sections = [...sidebar.querySelectorAll('[data-feed]')];
const section = sections.find(link => link.dataset.feed === params.get('feed')) || sections[0];
const drawer = $('#drawer');
const desktop = matchMedia('(min-width: 1200px)');
const byId = new Map(videos.map(item => [item.id, item]));
const channels = new Map(data.channels.map(item => [item.channel_id, item]));
const handles = new Map(data.channels.filter(c => c.uploader_id).map(c => [c.uploader_id, c.channel_id]));
// Keep older handle links and suggestions that have only a display name working.
const names = new Map(videos.filter(v => v.uploader_id).map(v => [v.channel, handles.get(v.uploader_id) || channelKey(v)]));
const owner = item => item.channel_id || handles.get(item.uploader_id) || item.uploader_id ||
  names.get(item.channel) || item.channel;
for (const item of videos) {
  if (item.unknown_channel) continue;
  const key = owner(item);
  if (!channels.has(key)) channels.set(key, item);
  else if (item.avatar && !channels.get(key).avatar) channels.get(key).avatar = item.avatar;
}
const requestedChannel = params.get('channel')?.trim();
const channel = handles.get(requestedChannel) || requestedChannel;
const feed = query ? 'search' : channel ? 'channel' : section.dataset.feed;
const profile = channels.get(channel);
if (feed === 'channel') discoverChannel(channel, profile);
if ($('#first-channel')) $('#first-channel').onclick = addChannel;

setupHeader(videos);
$('#query').value = query || '';

function syncMenu() {
  document.body.classList.toggle('compact', desktop.matches && storage.get('compact', false));
  $('#nav').ariaExpanded = String(desktop.matches ? !document.body.classList.contains('compact') : drawer.open);
}
$('#nav').onclick = () => {
  if (desktop.matches) {
    storage.set('compact', !document.body.classList.contains('compact'));
  } else {
    drawer.append(sidebar);
    drawer.showModal();
  }
  syncMenu();
};
$('#drawer button').onclick = () => drawer.close();
drawer.onclick = event => {
  if (event.target === drawer) drawer.close();
};
drawer.onclose = () => {
  $('#home').before(sidebar);
  syncMenu();
};
desktop.onchange = () => {
  drawer.close();
  syncMenu();
};
syncMenu();

function shortcuts() {
  modal('Keyboard shortcuts',
    el('div','key-row','Search',el('kbd','','/')),
    el('div','key-row','Close menu or search',el('kbd','','Esc')),
    el('div','key-row','Keyboard shortcuts',el('kbd','','?')));
}
$('#help').onclick = () => {
  drawer.close();
  shortcuts();
};
document.addEventListener('keydown', event => {
  if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey || event.altKey ||
      event.target.matches('input') || $('dialog[open]')) return;
  if (event.key === '/') search();
  else if (event.key === '?') shortcuts();
  else return;
  event.preventDefault();
});
if (!query && !channel) section.setAttribute('aria-current', 'page');
$('#account').onclick = event => {
  menu(event.currentTarget, $('#account-options').content.cloneNode(true), ...sections.map(link => {
    const copy = link.cloneNode(true);
    copy.className = 'menu-item';
    return copy;
  }), menuItem('keys', 'Keyboard shortcuts', shortcuts));
};
const subscribed = () => {
  const subscriptions = storage.get('subscriptions', []);
  return videos.filter(item => !item.unknown_channel && isSubscribed(subscriptions, channels.get(owner(item)))).sort(newest);
};
$('#notifications').onclick = () => {
  const links = subscribed().map(item => menuItem('play', item.title, item.url));
  modal('Latest from your subscriptions',
    ...(links.length ? links : [el('p','','Subscribe to a channel to see new videos here.')]));
};

function avatar(item) {
  const name = item.channel;
  const node = el('span','avatar',Array.from(name)[0].toUpperCase());
  node.ariaHidden = 'true';
  const photo = !item.unknown_channel && channels.get(owner(item))?.avatar;
  if (photo) {
    const image = el('img');
    image.alt = '';
    image.src = photo;
    image.onerror = () => image.remove();
    node.append(image);
  }
  const hue = Array.from(name).reduce((n, ch) => (n * 31 + ch.codePointAt(0)) % 360, 0);
  node.style.backgroundColor = 'hsl(' + hue + ' 52% 38%)';
  return node;
}

const channelList = $('#channels');
channelList.hidden = !channels.size;
for (const item of channels.values()) {
  const link = el('a','',avatar(item),el('span','name',item.channel));
  link.href = channelUrl(item);
  if (owner(item) === channel) link.setAttribute('aria-current','page');
  channelList.append(link);
}
if (channels.size > 6) {
  const more = button('Show more', () => {
    const open = channelList.classList.toggle('expanded');
    more.ariaExpanded = String(open);
    more.ariaLabel = more.lastChild.textContent = open ? 'Show less' : 'Show more';
  }, '',icon('chevron'), 'Show more');
  more.ariaExpanded = 'false';
  channelList.append(more);
}

function card(item, saved) {
  const thumbnail = el('span','thumb',icon('play'));
  if (item.thumbnail) {
    const image = el('img');
    image.alt = '';
    image.loading = 'lazy';
    image.onerror = () => image.remove();
    image.src = item.thumbnail;
    thumbnail.append(image);
  }
  if (item.duration) {
    thumbnail.append(el('span','duration',clock(item.duration)));
    const position = storage.get('position:' + item.id, 0);
    if (position > 0) {
      const progress = el('span','progress');
      progress.style.width = Math.min(100, position / item.duration * 100) + '%';
      thumbnail.append(progress);
    }
  }
  const imageLink = el('a','cover',thumbnail);
  imageLink.href = (feed === 'search' ? searchLink(item.url) : item.url) + '&play=1';
  if (!item.local) imageLink.title = 'Download and watch ' + item.title;
  imageLink.tabIndex = -1;
  imageLink.ariaHidden = 'true';
  const title = el('a','title',item.title);
  title.href = imageLink.href;
  title.title = imageLink.title || item.title;
  addScore(item, thumbnail, title, imageLink);
  const author = el('a','author',item.channel);
  if (item.channel_is_verified) author.append(icon('verified'));
  const photo = el('a','',avatar(item));
  photo.tabIndex = -1;
  photo.ariaLabel = item.channel;
  if (!item.unknown_channel) author.href = photo.href = channelUrl(channels.get(owner(item)) || item);

  const stats = [];
  if (item.view_count != null) stats.push(compact(item.view_count) + (item.view_count === 1 ? ' view' : ' views'));
  if (item.timestamp) stats.push(ago(item.timestamp));
  const caption = el('div','caption',el('h2','',title),author,el('div','',stats.join(' • ')));

  const saveLabel = () => saved.includes(item.id) ? 'Remove from Watch later' : 'Save to Watch later';
  function save() {
    toggleSaved(saved, item);
    if (feed === 'saved') render();
    else updateSave();
  }
  const quickSave = button(saveLabel(),save,'quick-save');
  function updateSave() {
    quickSave.title = quickSave.ariaLabel = saveLabel();
    quickSave.replaceChildren(icon(saved.includes(item.id) ? 'check' : 'clock'));
  }
  updateSave();
  const actions = button('More options for ' + item.title, () => {
    const options = [menuItem('clock',saveLabel(),save),
      menuItem('save','Save to playlist',() => addToPlaylist(item)), menuItem('share','Share',() => share(item))];
    if (feed === 'home') {
      options.push(...hideOptions(item, render));
    } else if (feed === 'history') {
      options.push(menuItem('close','Remove from history',() => {
        storage.set('history', storage.get('history', []).filter(id => id !== item.id));
        render();
      }));
    }
    menu(actions, ...options);
  }, 'circle',icon('more','vertical'));
  return el('article','video-card',imageLink,quickSave,el('div','byline',photo,caption,actions));
}

function newest(a,b) {
  return (b.timestamp || 0) - (a.timestamp || 0);
}

// Once a channel has a real upload list, don't mix in name-only suggestions.
const uploads = feed === 'channel' ? videos.filter(v => !v.unknown_channel && owner(v) === channel &&
  (!profile?.listed || v.local || v.channel_id === channel)) : [];
let sort = 'Latest';
if (feed === 'channel' && profile) {
  showProfile(profile, avatar(profile), uploads.length);
  $('#channel-videos').hidden = !uploads.length;
  const controls = $('#channel-videos').querySelectorAll('button');
  for (const control of controls) {
    control.onclick = () => {
      sort = control.textContent;
      for (const option of controls) option.ariaPressed = String(option === control);
      render();
    };
  }
}

const filters = $('#filters');
const presets = ['All', 'Recently uploaded', 'Most viewed', 'Unwatched'];
const topics = new Set(videos.map(item => item.topic).filter(name => name && !presets.includes(name)));
const choices = ['All', ...topics, ...presets.slice(1)];
let selected = choices.includes(params.get('topic')) ? params.get('topic') : 'All';
const recommendations = feed === 'home' ? homeSuggestions(videos) : null;
let page = 1;
if (videos.length && feed === 'home') {
  for (const name of choices) {
    filters.append(button(name,event => {
      selected = name;
      page = 1;
      const url = new URL(location.href);
      if (name === 'All') url.searchParams.delete('topic');
      else url.searchParams.set('topic', name);
      history.replaceState(null,'',url);
      render();
      window.scrollTo(0,0);
      event.currentTarget.scrollIntoView({block:'nearest',inline:'nearest'});
    }));
  }
  setupTopicScroll(filters);
  $('#previous-page').onclick = () => changePage(page - 1);
  $('#next-page').onclick = () => changePage(page + 1);
}
$('#restore').onclick = restore;

function changePage(number) {
  page = number;
  render();
  window.scrollTo(0,0);
  $('#grid .title')?.focus({preventScroll:true});
}

function homePage(recent) {
  let filter, compare;
  if (topics.has(selected)) filter = item => item.topic === selected;
  else if (selected === 'Recently uploaded') compare = newest;
  else if (selected === 'Most viewed') compare = (a,b) => (b.view_count || 0) - (a.view_count || 0);
  else if (selected === 'Unwatched') {
    const seen = new Set(recent);
    filter = item => !seen.has(item.id);
  }
  const result = recommendations(page, filter, compare);
  page = result.page;
  $('#home-pages').hidden = result.pages < 2;
  $('#previous-page').disabled = page === 1;
  $('#next-page').disabled = page >= result.pages;
  $('#home-pages [role=status]').textContent = 'Page ' + page + ' of ' + result.pages;
  return result.items;
}

function render() {
  $('#restore').hidden = feed !== 'home' || !hasHidden();
  if (!videos.length) {
    $('#welcome').hidden = feed !== 'home';
    $('#topics').hidden = true;
  }
  if (!videos.length && feed === 'home') return;
  const saved = storage.get('saved', []);
  const recent = storage.get('history', []);
  let heading = section.textContent;
  let hint = 'Try another filter or return to your home feed.';
  let items = videos;
  switch (feed) {
    case 'search':
      items = matches(videos, query);
      heading = 'Search results for “' + query + '”';
      hint = 'Try a different title, channel or topic.';
      break;
    case 'channel':
      items = uploads.slice().sort((a,b) => newest(a,b) || (a.list_position || 0) - (b.list_position || 0));
      if (sort === 'Popular') items.sort((a,b) => (b.view_count || 0) - (a.view_count || 0));
      if (sort === 'Oldest') items.reverse();
      heading = profile ? '' : channel;
      if (profile?.channel_id && $('#create')) hint = 'Select Update video list to check for new uploads.';
      break;
    case 'subscriptions':
      items = subscribed();
      hint = 'Subscribe to a channel on the watch page to see its videos here.';
      break;
    case 'saved':
      items = savedItems(videos, saved);
      hint = 'Choose Save to Watch later from a video’s menu.';
      break;
    case 'liked':
      items = videos.filter(v => storage.get('rating:' + v.id, 0) === 1);
      hint = 'Videos you like on the watch page will appear here.';
      break;
    case 'history':
      items = recent.map(id => byId.get(id)).filter(Boolean);
      hint = 'Videos you play in this browser will appear here.';
      break;
    case 'downloads':
      items = videos.filter(v => v.local);
      hint = $('#create') ? 'Use Create to download a video by its YouTube or Nico ID.' : 'No local videos yet.';
      break;
    default:
      heading = '';
      items = homePage(recent);
      if (selected === 'All') hint = 'Review your hidden suggestions in Settings or search the library.';
  }
  $('#topics').hidden = feed !== 'home';
  for (const option of filters.children) option.ariaPressed = String(option.textContent === selected);
  $('#heading').hidden = !heading;
  $('#heading').textContent = heading;
  const title = feed === 'channel' && profile ? profile.channel : heading;
  document.title = title ? title + ' - MyTube' : 'MyTube';
  const grid = $('#grid');
  if (feed === 'home') grid.replaceChildren(...items.map(v => card(v, saved)));
  else renderLibrary(grid, items, saved);
  $('#no-results').hidden = !!items.length;
  $('#no-results h2').textContent = query ? 'No results found' : feed === 'home' ? 'No matching suggestions' : 'No videos here yet';
  $('#no-results p').textContent = hint;
  const offer = $('#no-results .watch-form');
  if (offer) {
    offer.hidden = !query || items.length > 0;
    if (!offer.hidden && /^(?:[a-zA-Z0-9_-]{11}|(?:nv:)?[a-z]{2}\d{1,18})$/.test(query)) offer.querySelector('input').value = query;
  }
}

function renderLibrary(grid, items, saved) {
  const more = $('#show-more');
  let offset = 0;
  function appendVideos() {
    const batch = items.slice(offset, offset + 48);
    grid.append(...batch.map(v => card(v, saved)));
    offset += batch.length;
    more.hidden = offset >= items.length;
  }
  grid.replaceChildren();
  more.onclick = appendVideos;
  appendVideos();
}

render();
window.addEventListener('pageshow', event => { if (event.persisted) render(); });
window.addEventListener('storage', event => {
  if (!event.key?.startsWith(storagePrefix + 'position:')) render();
});
