import { setupRanking } from './preferences.js';
import { hasHidden, homeSuggestions, restore } from './discovery.js';
import { videoCard } from './cards.js';
import { $, data, el, icon, button, feedSettings, menuItem, menu, modal, storage, storagePrefix,
  shortcuts, toast, watchHistory } from './ui.js';
import { setupTopicScroll, savedItems } from './browse.js';
import { addChannel, channelStats, discoverChannel, isSubscribed, showProfile, unsubscribe } from './channel.js';
import { channelUrl } from './directory.js';
import { directory } from './sidebar.js';
import { subscriptionFeed } from './subscriptions.js';
import { setupTabs } from './search-tabs.js';
import { channelVideos, uploadSection } from './channel-videos.js';
import { setupLoadMore } from './pagination.js';
import { homeBlocks } from './home-blocks.js';
import { estimatedPlays } from './replays.js';
import { creatorKey } from './ranking.js';

const { videos } = data;
const params = new URLSearchParams(location.search);
const sections = [...document.querySelectorAll('#sidebar [data-feed]')];
const section = sections.find(link => link.dataset.feed === params.get('feed')) || sections[0];
const byId = new Map(videos.map(item => [item.id, item]));
const { channel, channels, sourceKey, avatar } = directory;
const feed = channel ? 'channel' : section.dataset.feed;
const profile = channels.get(channel);
if (feed === 'channel') discoverChannel(channel, profile);
if ($('#first-channel')) $('#first-channel').onclick = addChannel;

if (!channel) section.setAttribute('aria-current', 'page');
$('#account').onclick = event => {
  menu(event.currentTarget, $('#account-options').content.cloneNode(true), ...sections.map(link => {
    const copy = link.cloneNode(true);
    copy.className = 'menu-item';
    return copy;
  }), menuItem('keys', 'Keyboard shortcuts', shortcuts));
};

function setupSubscriptionPreview() {
  const preview = $('#subscription-preview');
  const list = el('ul', 'subscription-list');
  const error = el('p');
  error.id = 'subscription-error';
  error.setAttribute('role', 'alert');
  let profiles = [];

  window.addEventListener('bellschange', render);
  preview.onclick = () => {
    error.textContent = '';
    list.replaceChildren(...profiles.map(row));
    modal('Your subscriptions', error, list);
  };

  function row({ item, total }) {
    const name = el('strong', '', item.channel);
    if (item.channel_is_verified) name.append(icon('verified'));
    const stats = channelStats(item, total).map(text => el('span', '', text));
    const details = el('span', 'grow', name, el('span', 'secondary', ...stats));
    const link = el('a', '', avatar(item), details);
    link.href = channelUrl(item);
    link.title = item.channel;
    const remove = button('Unsubscribe from ' + item.channel, () => leave(item), 'pill', 'Unsubscribe');
    return el('li', '', link, remove);
  }

  async function leave(item) {
    if (list.ariaBusy === 'true') return;
    list.ariaBusy = 'true';
    error.textContent = '';
    try {
      await unsubscribe(item);
    } catch {
      const message = 'Couldn’t unsubscribe from ' + item.channel + '. Please try again.';
      if (list.closest('dialog[open]')) error.textContent = message;
      else toast(message);
      return;
    } finally {
      list.ariaBusy = 'false';
    }
    render();
  }

  return next => {
    const count = next.length;
    if (count === profiles.length && next.every(({ item }, i) => profiles[i].item === item)) return;
    profiles = next;
    preview.hidden = !count;
    preview.ariaLabel = 'Manage subscriptions, ' + count + (count === 1 ? ' channel' : ' channels');
    $('#subscription-count').textContent = '(' + count.toLocaleString() + ')';
    $('.subscription-avatars').replaceChildren(...profiles.slice(0, 6).map(({ item }) => {
      const photo = avatar(item);
      photo.title = item.channel;
      return photo;
    }));

    if (!list.closest('dialog[open]')) return;
    if (!count) {
      $('#dialog').close();
      $('#heading').focus();
      return;
    }
    const index = [...list.children].indexOf(document.activeElement.closest('li'));
    list.replaceChildren(...profiles.map(row));
    if (index >= 0) list.children[Math.min(index, count - 1)].querySelector('a').focus();
  };
}

const renderSubscriptions = feed === 'subscriptions' && setupSubscriptionPreview();

function renderHistoryPause() {
  const paused = watchHistory.paused;
  $('#pause-history').replaceChildren(icon(paused ? 'play' : 'pause'), paused ? 'Resume history' : 'Pause history');
  $('#history-status').textContent = paused ? 'History is paused. New plays won’t be added.' : '';
  $('#no-results p').textContent = paused ? 'Resume history to save new plays.' : 'Videos you play in this browser will appear here.';
}

if (feed === 'history') {
  const pause = $('#pause-history');
  $('#history-actions').hidden = false;
  $('#no-results .icon use').setAttribute('href', '/static/icons.svg#history');
  pause.onclick = () => {
    watchHistory.paused = !watchHistory.paused;
    renderHistoryPause();
  };
  $('#clear-history').onclick = () => {
    const cancel = button('Cancel', () => $('#dialog').close(), 'pill');
    const clear = button('Clear history', () => {
      $('#dialog').close();
      watchHistory.clear();
      render();
      pause.focus();
    }, 'pill white');
    modal('Clear watch history?',
      el('p', '', 'This clears watch history and replay counts for this account in this browser. Your downloads and playback positions will stay saved.'),
      el('div', 'history-confirm', cancel, clear));
    cancel.focus();
  };
}

function newest(a,b) {
  return (b.timestamp || 0) - (a.timestamp || 0);
}

const uploads = channelVideos(directory, videos);
const { labels } = uploads;
let page = 1;
let sort = 'Latest';
let activeSource;
let requestedSection = params.get('tab');
const select = $('#update-source select');
const updateSource = () => activeSource || select?.value || channel;
const getShorts = $('[data-update="shorts"]');
const youtubeChannel = id => /^UC[\w-]{22}$/.test(id);
const firstYouTube = profile?.layout === 'combined' && [...labels.keys()].find(youtubeChannel);
let previousSource;
const sectionsBar = $('#upload-sections');
for (const control of sectionsBar.children) {
  control.hidden = !!channel && control.dataset.section === 'all';
  control.onclick = () => {
    requestedSection = control.dataset.section;
    page = 1;
    const url = new URL(location.href);
    url.searchParams.set('tab', requestedSection);
    history.replaceState(null, '', url);
    render();
  };
}
if (feed === 'channel' && profile) {
  if (select && profile.layout === 'combined') {
    $('#update-source').hidden = false;
    for (const [id, label] of labels) select.append(new Option(label, id));
  }
  showProfile(profile, avatar(profile), uploads.total, updateSource);
  const controls = $('#channel-videos').querySelectorAll('button');
  for (const control of controls) {
    control.onclick = () => {
      sort = control.textContent;
      page = 1;
      for (const option of controls) option.ariaPressed = String(option === control);
      render();
    };
  }
}

function selectUploads(grid, items) {
  const canGetShorts = getShorts && profile?.channel_id && (firstYouTube || youtubeChannel(updateSource()));
  const result = uploadSection(items, requestedSection, { channel, canGetShorts });
  const shorts = result.section === 'shorts';
  sectionsBar.hidden = !result.section;
  for (const control of sectionsBar.children) {
    control.ariaPressed = String(control.dataset.section === result.section);
  }
  // A combined page may default to Nico. Keep that choice for its Videos section.
  if (select && firstYouTube) {
    for (const option of select.options) option.disabled = shorts && !youtubeChannel(option.value);
    if (shorts && !youtubeChannel(select.value)) {
      previousSource = select.value;
      select.value = firstYouTube;
    } else if (!shorts && previousSource) {
      select.value = previousSource;
      previousSource = null;
    }
  }
  if (getShorts && profile?.channel_id) {
    getShorts.hidden = !shorts || !canGetShorts;
    $('[data-update="videos"]').hidden = !getShorts.hidden;
  }
  $('#channel-videos').hidden = !profile || !result.items.length;
  $('#channel-videos h2').hidden = !!result.section;
  grid.classList.toggle('shorts-grid', shorts);
  if (!activeSource) grid.ariaLabel = shorts ? 'Shorts' : 'Videos';
  $('#show-more').textContent = shorts ? 'Show more Shorts' : 'Show more videos';
  return result;
}

const filters = $('#filters');
const infinite = feedSettings.infinite_scroll;
const setNextPage = setupLoadMore($('#show-more'), infinite);
const presets = ['All', 'Recently uploaded', 'Most viewed', 'Unwatched'];
const topics = new Set(videos.map(item => item.topic).filter(name => name && !presets.includes(name)));
const choices = ['All', ...topics, ...presets.slice(1)];
let selected = choices.includes(params.get('topic')) ? params.get('topic') : 'All';
let recommendations, rankedWithHistory;
if (videos.length && feed === 'home') {
  $('#customize-home').onclick = () => {
    const controls = $('#block-settings').content.cloneNode(true);
    setupRanking(controls.querySelector('form'));
    modal('Home blocks', controls);
  };
  window.addEventListener('bellschange', render);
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

function offerNextPage(hasMore, append) {
  setNextPage(hasMore ? manual => {
    page++;
    append(manual);
  } : null);
}

function renderHome(grid, recent, saved) {
  // Discard cached comparisons when history is cleared in another tab or before navigating back.
  if (!recommendations || (rankedWithHistory && !recent.length)) {
    recommendations = homeSuggestions(videos);
    rankedWithHistory = recent.length > 0;
  }
  const subscriptions = storage.get('subscriptions', []);
  const size = feedSettings.weights.page_size;
  const blocks = homeBlocks(feedSettings.blocks, {
    recent, byId, pageSize:size,
    creator:item => item.unknown_channel ? null : creatorKey(channels.get(directory.owner(item)) || item),
    subscribed:item => isSubscribed(subscriptions, item),
    plays:id => estimatedPlays(storage, id)
  });
  const all = selected === 'All';
  let filter, compare;
  if (topics.has(selected)) filter = item => item.topic === selected;
  else if (selected === 'Recently uploaded') compare = newest;
  else if (selected === 'Most viewed') compare = (a,b) => (b.view_count || 0) - (a.view_count || 0);
  else if (selected === 'Unwatched') {
    const seen = new Set(recent);
    filter = item => !seen.has(item.id);
  }
  const include = item => blocks.include(item) && (!filter || filter(item));
  grid.replaceChildren();
  homeBatches.length = 0;
  function showPage(manual) {
    // A redraw (e.g. hiding a suggestion) must restore all pages already visible.
    const result = recommendations(page, include, compare, infinite && !grid.childElementCount, all ? blocks.select : null);
    page = result.page;
    for (let i = 0; i < result.items.length; i += size) {
      const batch = blocks.layout(result.items.slice(i, i + size), all);
      appendHome(grid, batch, blocks.count, saved, manual);
    }
    if (infinite) {
      offerNextPage(page < result.pages, showPage);
    } else {
      $('#home-pages').hidden = result.pages < 2;
      $('#previous-page').disabled = page === 1;
      $('#next-page').disabled = page >= result.pages;
      $('#home-pages [role=status]').textContent = 'Page ' + page + ' of ' + result.pages;
    }
  }
  showPage();
}

function render() {
  $('#restore').hidden = feed !== 'home' || !hasHidden();
  if (!videos.length) {
    $('#welcome').hidden = feed !== 'home';
    $('#home-tools').hidden = true;
  }
  if (!videos.length && feed === 'home') return;
  const saved = storage.get('saved', []);
  const recent = watchHistory.recent;
  let heading = section.textContent;
  let hint = 'Try another filter or return to your home feed.';
  let items = videos;
  switch (feed) {
    case 'channel':
      items = uploads.sorted(sort, activeSource);
      heading = profile ? '' : channel;
      if (profile?.channel_id && $('#create')) hint = 'Select Update video list to check for new uploads.';
      break;
    case 'subscriptions': {
      const subscriptions = storage.get('subscriptions', []);
      const followed = subscriptionFeed(directory, videos, item => isSubscribed(subscriptions, item));
      renderSubscriptions(followed.profiles);
      items = followed.items.sort(newest);
      hint = followed.profiles.length ? 'No videos from your subscriptions are available yet.' :
        'Subscribe to a channel on the watch page to see its videos here.';
      break;
    }
    case 'saved':
      items = savedItems(videos, saved);
      hint = 'Choose Save to Watch later from a video’s menu.';
      break;
    case 'liked':
      items = videos.filter(v => storage.get('rating:' + v.id, 0) === 1);
      hint = 'Videos you like on the watch page will appear here.';
      break;
    case 'history':
      $('#clear-history').disabled = !recent.length;
      items = recent.map(id => byId.get(id)).filter(Boolean);
      break;
    case 'downloads':
      items = videos.filter(v => v.local);
      hint = $('#create') ? 'Use Create to download a video by its YouTube or Nico ID.' : 'No local videos yet.';
      break;
    default:
      heading = '';
      if (selected === 'All') hint = 'Check Customize Home and your hidden suggestions, or search the library.';
  }
  $('#home-tools').hidden = feed !== 'home';
  for (const option of filters.children) option.ariaPressed = String(option.textContent === selected);
  $('.feed-heading').hidden = !heading;
  $('#heading').textContent = heading;
  const title = feed === 'channel' && profile ? profile.channel : heading;
  document.title = title ? title + ' - MyTube' : 'MyTube';
  const grid = $('#grid');
  let emptyTitle = 'No videos here yet';
  if (feed === 'home') renderHome(grid, recent, saved);
  else {
    const result = selectUploads(grid, items);
    items = result.items;
    if (result.section === 'shorts') {
      emptyTitle = 'No Shorts here yet';
      if (getShorts && !getShorts.hidden) hint = 'Select Get Shorts to check this channel for new Shorts.';
    }
    renderLibrary(grid, items, saved);
  }
  $('#no-results').hidden = !!grid.childElementCount;
  $('#no-results h2').textContent = feed === 'home' ? 'No matching suggestions' : emptyTitle;
  if (feed === 'history') renderHistoryPause();
  else $('#no-results p').textContent = hint;
}

function homeRow(key, items, count, saved) {
  const {label, icon:symbol, mode} = feedSettings.blocks[key];
  const row = el('div', key === 'block_shorts' ? 'block-row shorts-row' : 'block-row');
  for (const item of items) {
    const card = videoCard(item, saved, feed, render);
    const n = ['listens','least','plays'].includes(mode) ? count(item) : 0;
    if (n) {
      const unit = mode === 'plays' ? 'play' : 'listen';
      const estimate = el('span', 'play-estimate', '≈ ' + n.toLocaleString() + ' ' + unit + (n === 1 ? '' : 's'));
      estimate.title = 'Estimated from how often you played at least half of this video';
      card.querySelector('.caption').append(estimate);
    }
    row.append(card);
  }
  const title = el('h2');
  const url = {block_shorts:'/shorts', block_again:'/?feed=history', block_subscriptions:'/?feed=subscriptions'}[key];
  if (url) {
    const link = el('a', '', icon(symbol), label, icon('chevron'));
    link.href = url;
    title.append(link);
  } else title.append(icon(symbol), label);
  const move = direction => row.scrollBy({left:direction * row.clientWidth});
  const back = button('Previous ' + label, () => move(-1), 'circle pill', icon('chevron', 'flip'));
  const next = button('More ' + label, () => move(1), 'circle pill', icon('chevron'));
  function updateArrows() {
    back.hidden = next.hidden = row.scrollWidth <= row.clientWidth;
    back.disabled = row.scrollLeft < 2;
    next.disabled = row.scrollLeft + row.clientWidth >= row.scrollWidth - 2;
  }
  row.onscroll = updateArrows;
  const section = el('section', 'home-block', el('div', 'block-heading', title, back, next), row);
  if (key === 'block_shorts') section.classList.add('shorts-shelf');
  section.ariaLabel = label;
  return {section, updateArrows};
}

// Keep rows between complete lines of cards, including when the sidebar changes width.
const homeBatches = [];
function arrangeBlocks(grid) {
  if (!homeBatches.length) return;
  const columns = getComputedStyle(grid).gridTemplateColumns.split(' ').length;
  for (const batch of homeBatches) {
    const {cards, shelves, end} = batch;
    if (batch.columns !== columns) {
      batch.columns = columns;
      for (const [index, shelf] of shelves.entries()) {
        grid.insertBefore(shelf.section, cards[columns * (1 + 2 * index)] || end);
      }
    }
    for (const shelf of shelves) shelf.updateArrows();
  }
}

if (feed === 'home') new ResizeObserver(() => arrangeBlocks($('#grid'))).observe($('#grid'));

function appendHome(grid, {regular, rows}, count, saved, manual) {
  const cards = regular.map(item => videoCard(item, saved, feed, render));
  const shelves = Array.from(rows, ([key, items]) => homeRow(key, items, count, saved));
  grid.append(...cards);
  if (shelves.length) {
    const end = document.createComment('End of Home page');
    grid.append(end);
    homeBatches.push({cards, shelves, end});
    arrangeBlocks(grid);
  }
  if (manual) (cards[0] || shelves[0].section).querySelector('.title').focus({preventScroll:true});
}

function renderLibrary(grid, items, saved) {
  const size = 48;
  page = Math.max(1, Math.min(page, Math.ceil(items.length / size)));
  let offset = 0;
  function appendVideos(manual) {
    const batch = items.slice(offset, page * size).map(v => videoCard(v, saved, feed, render, labels.get(sourceKey(v))));
    grid.append(...batch);
    if (manual) batch[0].querySelector('.title').focus({preventScroll:true});
    offset += batch.length;
    offerNextPage(offset < items.length, appendVideos);
  }
  grid.replaceChildren();
  appendVideos();
}

if (profile?.layout === 'tabs') {
  const list = $('#channel-tabs');
  list.hidden = false;
  const grid = $('#grid');
  grid.setAttribute('role', 'tabpanel');
  grid.removeAttribute('aria-label');
  grid.tabIndex = 0;
  const tabs = [];
  for (const [id, label] of labels) {
    const tab = el('button', '', label);
    tab.id = 'channel-tab-' + tabs.length;
    tab.dataset.source = id;
    tab.setAttribute('role', 'tab');
    tab.setAttribute('aria-controls', 'grid');
    tabs.push(tab);
    list.append(tab);
  }
  const initial = labels.has(params.get('source')) ? params.get('source') : uploads.initial;
  setupTabs(tabs, tabs.find(tab => tab.dataset.source === initial), tab => {
    activeSource = tab.dataset.source;
    page = 1;
    list.scrollLeft += tab.getBoundingClientRect().left - list.getBoundingClientRect().left -
      (list.clientWidth - tab.offsetWidth) / 2;
    grid.setAttribute('aria-labelledby', tab.id);
    const url = new URL(location.href);
    url.searchParams.set('source', activeSource);
    history.replaceState(null, '', url);
    render();
  });
} else render();
window.addEventListener('pageshow', event => { if (event.persisted) render(); });
window.addEventListener('storage', event => {
  if (event.key === storagePrefix + 'historyPaused') {
    if (feed === 'history') renderHistoryPause();
  } else if (!event.key?.startsWith(storagePrefix + 'position:') && !event.key?.startsWith(storagePrefix + 'replays:')) render();
});
