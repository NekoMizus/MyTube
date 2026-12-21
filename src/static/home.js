import { $, data, el, icon, button, clock, compact, ago, menuItem, menu, modal, storage, storagePrefix, toast, search } from './ui.js';
import { matches, setupHeader, setupTopicScroll, share, toggleList } from './browse.js';

const { videos } = data;
const params = new URLSearchParams(location.search);
const query = params.get('q')?.trim();
const channel = params.get('channel');
const sidebar = $('#sidebar');
const sections = [...sidebar.querySelectorAll('[data-feed]')];
const section = sections.find(link => link.dataset.feed === params.get('feed')) || sections[0];
const feed = query ? 'search' : channel ? 'channel' : section.dataset.feed;
const drawer = $('#drawer');
const desktop = matchMedia('(min-width: 1200px)');
const byId = new Map(videos.map(item => [item.id, item]));
// Related snapshots sometimes have just the channel name. Reuse known local handles.
const handles = new Map(videos.filter(v => v.uploader_id).map(v => [v.channel, v.uploader_id]));
const owner = item => item.uploader_id || handles.get(item.channel) || item.channel;
const channels = new Map();
for (const item of videos) {
  if (!channels.has(owner(item)) || item.avatar) channels.set(owner(item), item);
}
const channelUrl = item => '?channel=' + encodeURIComponent(owner(item));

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
  return videos.filter(item => subscriptions.includes(owner(item))).sort(newest);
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
  const photo = channels.get(owner(item)).avatar;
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
  imageLink.href = item.url + '&play=1';
  if (!item.local) imageLink.title = 'Download and watch ' + item.title;
  imageLink.tabIndex = -1;
  imageLink.ariaHidden = 'true';
  const title = el('a','title',item.title);
  title.href = imageLink.href;
  title.title = imageLink.title || item.title;
  const author = el('a','author',item.channel);
  if (item.channel_is_verified) author.append(icon('verified'));
  const photo = el('a','',avatar(item));
  photo.tabIndex = -1;
  photo.ariaLabel = item.channel;
  author.href = photo.href = channelUrl(item);

  const stats = [];
  if (item.view_count != null) stats.push(compact(item.view_count) + (item.view_count === 1 ? ' view' : ' views'));
  if (item.timestamp) stats.push(ago(item.timestamp));
  const caption = el('div','caption',el('h2','',title),author,el('div','',stats.join(' • ')));

  const saveLabel = () => saved.includes(item.id) ? 'Remove from Watch later' : 'Save to Watch later';
  function save() {
    const added = toggleList(saved, 'saved', item.id);
    toast(added ? 'Saved to Watch later' : 'Removed from Watch later');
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
    const options = [menuItem('clock',saveLabel(),save), menuItem('share','Share',() => share(item))];
    if (feed === 'home') {
      options.push(menuItem('close','Not interested',() => {
        toggleList(storage.get('dismissed', []),'dismissed',item.id);
        render();
      }));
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

const filters = $('#filters');
const presets = ['All', 'Recently uploaded', 'Most viewed', 'Unwatched'];
const topics = new Set(videos.map(item => item.topic).filter(name => name && !presets.includes(name)));
const choices = ['All', ...topics, ...presets.slice(1)];
let selected = choices.includes(params.get('topic')) ? params.get('topic') : 'All';
if (videos.length && feed === 'home') {
  for (const name of choices) {
    filters.append(button(name,event => {
      selected = name;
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
  $('#restore').onclick = () => {
    storage.set('dismissed', []);
    render();
    window.scrollTo(0,0);
    toast('Hidden videos restored');
  };
}

function render() {
  if (!videos.length) {
    $('#welcome').hidden = feed !== 'home';
    $('#topics').hidden = true;
  }
  if (!videos.length && feed === 'home') return;
  const saved = storage.get('saved', []);
  const dismissed = storage.get('dismissed', []);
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
      items = videos.filter(v => owner(v) === channel);
      heading = items[0]?.channel || channel;
      break;
    case 'subscriptions':
      items = subscribed();
      hint = 'Subscribe to a channel on the watch page to see its videos here.';
      break;
    case 'saved':
      items = videos.filter(v => saved.includes(v.id));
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
      hint = $('#create') ? 'Use Create to download a video by its YouTube ID.' : 'No local videos yet.';
      break;
    default:
      heading = '';
      items = videos.filter(v => !dismissed.includes(v.id));
      if (topics.has(selected)) items = items.filter(v => v.topic === selected);
      else if (selected === 'Recently uploaded') items.sort(newest);
      else if (selected === 'Most viewed') items.sort((a,b) => (b.view_count || 0) - (a.view_count || 0));
      else if (selected === 'Unwatched') items = items.filter(v => !recent.includes(v.id));
  }
  $('#topics').hidden = feed !== 'home';
  for (const option of filters.children) option.ariaPressed = String(option.textContent === selected);
  $('#heading').hidden = !heading;
  $('#heading').textContent = heading;
  document.title = heading ? heading + ' - MyTube' : 'MyTube';
  $('#grid').replaceChildren(...items.map(v => card(v,saved)));
  $('#no-results').hidden = !!items.length;
  $('#no-results h2').textContent = query ? 'No results found' : 'No videos here yet';
  $('#no-results p').textContent = hint;
  const offer = $('#no-results .watch-form');
  if (offer) {
    offer.hidden = !query || items.length > 0;
    if (!offer.hidden && /^[a-zA-Z0-9_-]{11}$/.test(query)) offer.querySelector('input').value = query;
  }
  $('#restore').hidden = feed !== 'home' || !dismissed.length;
}
render();
window.addEventListener('pageshow', event => { if (event.persisted) render(); });
window.addEventListener('storage', event => {
  if (!event.key?.startsWith(storagePrefix + 'position:')) render();
});
