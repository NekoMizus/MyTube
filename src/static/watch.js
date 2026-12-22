import { hasHidden, hideOptions, suggestions } from './discovery.js';
import { addScore } from './score.js';
import { setupScoreDetails } from './score-details.js';
import { $, data, feedSettings, info, el, icon, button, clock, compact, ago, menuItem, menu, modal, toast, storage, shortcuts } from './ui.js';
import { seek, openPanel, goTo, setNext, setPlaybackMode, updateChapters } from './player.js';
import { updatePoster } from './settings.js';
import { matches, searchLink, setupHeader, setupTopicScroll, share, toggleSaved, savedItems, addToPlaylist } from './browse.js';
import { channelDirectory, channelUrl, isSubscribed, setupSubscription } from './channel.js';
import { setupSidebar, renderChannels } from './sidebar.js';
import { creatorKey } from './ranking.js';
import { prose, renderComments } from './comments.js';
import { track } from './telemetry.js';
import { downloadJob } from './jobs.js';

const video = $('#video');
track(video, data, feedSettings, storage);
const list = [info,...data.related];
setupSidebar(shortcuts);
renderChannels(channelDirectory(data.channels, list));
const saved = storage.get('saved', []);
const stats = $('#stats');

function save(item) {
  toggleSaved(saved, item);
  updateSave();
}

function updateSave() {
  $('#save span').textContent = saved.includes(info.id) ? 'Saved' : 'Save';
  $('#save').ariaPressed = String(saved.includes(info.id));
}
$('#save').onclick = () => save(info);
updateSave();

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

$('#share').onclick = () => share(info, info.local ? video : null);
$('#more').onclick = () => {
  const options = [menuItem('save',saved.includes(info.id) ? 'Remove from Watch later' : 'Save to Watch later',() => save(info)),
    menuItem('save','Save to playlist',() => addToPlaylist(info))];
  if (info.local) {
    const download = menuItem('download','Download',data.sources[0].url);
    download.download = '';
    options.push(download, menuItem('loop', video.loop ? 'Turn off loop' : 'Loop', () => setPlaybackMode(video.loop ? 'off' : 'loop')));
  }
  if (data.tracks.length) options.push(menuItem('cc','Show transcript',() => openPanel('Transcript')));
  menu($('#more'),...options,menuItem('keys','Keyboard shortcuts',shortcuts));
};

const summary = $('#summary');
setupScoreDetails(info.id);
const versions = document.querySelectorAll('#versions button');
versions.forEach((control, index) => {
  control.onclick = () => {
    for (const item of versions) item.ariaPressed = String(control === item);
    $('#description-text').replaceChildren(prose(info.versions[index].description));
  };
});

async function requestAsset(control, body) {
  const status = control.parentElement.querySelector('[role=status]');
  control.disabled = true;
  status.textContent = 'Updating…';
  try {
    const response = await downloadJob('/watch/' + encodeURIComponent(info.id) + '/' + control.dataset.asset, body);
    if (response.ok) {
      status.replaceChildren('Saved. ', button('Reload to view', () => location.reload(), 'timestamp'));
    } else {
      const result = await response.json().catch(() => ({}));
      status.textContent = result.error || 'Reload to check your permissions.';
    }
  } catch {
    status.textContent = 'Connection lost. Check your download queue.';
  } finally {
    control.disabled = false;
  }
}
for (const control of document.querySelectorAll('[data-asset]')) {
  if (!control.form) control.onclick = () => requestAsset(control);
}
$('#track-download')?.addEventListener('submit', event => {
  event.preventDefault();
  if (event.submitter) requestAsset(event.submitter, new FormData(event.currentTarget));
});
function renderDetails() {
  rate();
  setupSubscription(info);
  $('#subscribers').textContent = info.channel_follower_count != null
    ? compact(info.channel_follower_count) + ' subscribers' : info.uploader_id || '';
  const date = info.timestamp ? new Date(info.timestamp * 1000) : null;
  const exactDate = date?.toLocaleDateString('en-US', {month:'short',day:'numeric',year:'numeric'});
  stats.title = [info.view_count != null && info.view_count.toLocaleString('en-US') + ' views', exactDate].filter(Boolean).join('  ');
  $('#description').hidden = !info.local && !data.has_info && !info.description && !stats.title;
  $('#description-text').replaceChildren(prose(info.description || ''));
  expand(!$('#expanded').hidden);
  fitSummary();
  $('#chapter-list').replaceChildren();
  if (info.chapters.length) $('#chapter-list').append(el('h2','','Chapters'));
  for (const chapter of info.chapters) {
    $('#chapter-list').append(button(chapter.title,() => {
      seek(chapter.start_time);
      window.scrollTo({top:0,behavior:'smooth'});
    },'',el('span','',clock(chapter.start_time)),chapter.title));
  }
}
function expand(open) {
  stats.textContent = open ? stats.title : [info.view_count != null && compact(info.view_count) + ' views',
    info.timestamp && ago(info.timestamp)].filter(Boolean).join('  ');
  summary.hidden = $('#expand').hidden = open;
  $('#expanded').hidden = !open;
  $('#description').classList.toggle('open',open);
  $('#expand').ariaExpanded = String(open);
}
function fitSummary() {
  const first = (info.description || '').split('\n')[0];
  const width = $('#description').clientWidth - 24;
  const ctx = document.createElement('canvas').getContext('2d');
  ctx.font = getComputedStyle(summary).font || '14px Roboto';
  let line = 1, sample = '', text = '';
  for (const word of first.split(' ')) {
    if (ctx.measureText(sample + word).width > width - (line === 2 ? 72 : 4)) {
      if (++line > 2) break;
      sample = '';
    }
    text += word + ' ';
    sample += word + ' ';
  }
  summary.textContent = text.trim();
}
$('#description').onclick = () => expand(true);
$('#collapse').onclick = event => {
  event.stopPropagation();
  expand(false);
  $('#description').scrollIntoView({block:'nearest'});
};
renderDetails();
document.fonts.ready.then(fitSummary);
new ResizeObserver(fitSummary).observe($('#details'));

function recommendation(item) {
  const thumbnail = el('span','thumb');
  if (item.thumbnail) {
    const img = el('img');
    img.alt = '';
    img.loading = 'lazy';
    img.src = item.thumbnail;
    thumbnail.append(img);
  }
  if (item.duration) thumbnail.append(el('span','duration',clock(item.duration)));
  const author = el('span','secondary',item.channel);
  if (item.channel_is_verified) author.append(icon('verified'));
  const details = [item.view_count != null && compact(item.view_count) + ' views',item.timestamp && ago(item.timestamp)];
  const copy = el('span','rec-text',el('strong','',item.title),author,el('span','secondary',details.filter(Boolean).join(' • ')));
  const link = el('a','',thumbnail,copy);
  link.href = item.url;
  link.title = item.title;
  addScore(item, thumbnail, link);
  link.onclick = e => {
    if (e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    goTo(item);
  };
  const actions = button('More options for ' + item.title,() => {
    menu(actions,menuItem('save',saved.includes(item.id) ? 'Remove from Watch later' : 'Save to Watch later',() => save(item)),
      menuItem('save','Save to playlist',() => addToPlaylist(item)), menuItem('share','Share',() => share(item)), ...hideOptions(item, recommendations));
  },'circle',icon('more','vertical'));
  return el('article','recommendation',link,actions);
}

const filters = $('#filters');
const byChannel = () => 'From ' + info.channel;
const sameChannel = item => !info.unknown_channel && creatorKey(item) === creatorKey(info);
let topic = 'All';
function recommendations() {
  const items = suggestions(data.related, info);
  setNext(data.playlist ? data.playlist.items[data.playlist.index + 1] : items[0]);
  const results = items.filter(v => topic === 'All' || v.topic === topic ||
    (topic === byChannel() && sameChannel(v)) || (topic === 'Downloads' && v.local));
  const container = $('#recommendations');
  container.replaceChildren();
  let shown = 0;
  const more = button('Show more recommendations', showBatch, 'pill', 'Show more');
  function showBatch() {
    const batch = results.slice(shown, shown + 50).map(recommendation);
    more.before(...batch);
    if (shown) batch[0].querySelector('a').focus({preventScroll:true});
    shown += batch.length;
    if (shown === results.length) more.remove();
  }
  container.append(more);
  showBatch();
  for (const option of filters.children) option.ariaPressed = String(option.textContent === topic);
  if (hasHidden()) {
    container.append(menuItem('settings', 'Manage hidden suggestions', '/settings/recommendations#exclusions'));
  }
}
function renderRelated() {
  const topics = new Set(['All']);
  if (data.related.some(sameChannel)) topics.add(byChannel());
  if (data.related.some(v => v.local)) topics.add('Downloads');
  for (const item of data.related) if (item.topic) topics.add(item.topic);
  if (!topics.has(topic)) topic = 'All';
  filters.replaceChildren();
  for (const name of topics) {
    filters.append(button(name,event => {
      topic = name;
      recommendations();
      event.currentTarget.scrollIntoView({behavior:'smooth',block:'nearest',inline:'center'});
    }));
  }
  $('#topics').hidden = !data.related.length;
  recommendations();
}
renderRelated();
setupTopicScroll(filters);

export function showMetadata(updated) {
  // Other modules and the search list hold references to the current video.
  Object.assign(info, updated.video, {unknown_channel: updated.video.unknown_channel});
  data.has_info = true;
  data.related = updated.related;
  renderChannels(channelDirectory(updated.channels, [info, ...data.related]));
  const known = new Set(list.map(item => item.id));
  list.push(...data.related.filter(item => !known.has(item.id)));
  document.title = info.title + ' - MyTube';
  $('h1').textContent = $('#screen-title').textContent = video.ariaLabel = info.title;
  updatePoster();
  const channel = $('#channel');
  if (!info.unknown_channel) channel.href = channelUrl(info);
  else channel.removeAttribute('href');
  const name = $('#channel strong');
  name.textContent = info.channel;
  if (info.channel_is_verified) name.append(icon('verified'));
  const avatar = $('#channel .avatar');
  avatar.textContent = info.channel[0];
  if (info.avatar) {
    const image = el('img');
    image.alt = '';
    image.src = info.avatar;
    avatar.append(image);
  }
  $('#subscribe').hidden = false;
  renderDetails();
  updateChapters();
  renderRelated();
  if ($('#comments') && updated.comments.length !== data.comments.length) {
    data.comments = updated.comments;
    renderComments();
  }
}

export function repairThumbnail() {
  downloadJob('/watch/' + encodeURIComponent(info.id) + '/thumbnail').catch(() => {});
}
if (data.needs_thumbnail) repairThumbnail();

function showList(name,items,empty='No videos here yet.') {
  const content = items.map(item => {
    const link = menuItem('play',item.title,item.url);
    link.onclick = e => {
      if (e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault();
      $('#dialog').close();
      if (item.id === info.id) window.scrollTo(0,0);
      else goTo({url:item.url});
    };
    return link;
  });
  modal(name,...(content.length ? content : [el('p','secondary',empty)]));
}
// Load the full library only when a viewer opens one of these controls.
let choices;
async function withLibrary(action) {
  choices ??= fetch('/library/choices', {mode:'same-origin', redirect:'error'}).then(async response => {
    if (!response.ok) throw new Error();
    const known = new Set(list.map(item => item.id));
    for (const item of (await response.json()).videos) {
      if (!known.has(item.id)) list.push(item);
    }
  });
  try {
    await choices;
  } catch {
    choices = null;
    toast('Couldn’t open the full library. Reload to check your access.');
    return;
  }
  action();
}

const watchLater = () => withLibrary(() => showList('Watch later', savedItems(list, saved)));
const subscribed = () => {
  const subscriptions = storage.get('subscriptions', []);
  return list.filter(v => isSubscribed(subscriptions, v) ||
    (sameChannel(v) && isSubscribed(subscriptions, info)));
};
function accountMenu(anchor) {
  menu(anchor,$('#account-options').content.cloneNode(true),
    menuItem('home','Home','/'),menuItem('download','Downloads',() => withLibrary(() => showList('Downloads',list.filter(v => v.local)))),
    menuItem('bell','Subscriptions',() => withLibrary(() => showList('Subscriptions',subscribed()))),
    menuItem('clock','Watch later', watchLater),menuItem('like','Liked videos',() => withLibrary(() =>
      showList('Liked videos',list.filter(v => storage.get('rating:' + v.id,0) === 1)))),
    menuItem('keys','Keyboard shortcuts',shortcuts));
}
$('#account').onclick = e => accountMenu(e.currentTarget);
$('#notifications').onclick = () => withLibrary(() => showList('Latest from your subscriptions',
  subscribed().sort((a,b) => b.timestamp - a.timestamp),'Subscribe to a channel to see new videos here.'));

setupHeader(list, query => withLibrary(() => {
  const results = matches(list, query).map(item => ({...item, url:searchLink(item.url)}));
  showList('Search results', results, 'No matching videos. Try a different title, channel or topic.');
}));
$('#query').addEventListener('focus', () => withLibrary(() => {
  if (document.activeElement === $('#query')) $('#query').oninput();
}), {once:true});
