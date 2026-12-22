import { $, data, info, el, icon, button, clock, compact, ago, menuItem, menu, modal, toast, storage, shortcuts } from './ui.js';
import { seek, openPanel, goTo, setNext, setPlaybackMode } from './player.js';
import { setupHeader, setupTopicScroll, share, toggleList, addToPlaylist } from './browse.js';
import { isSubscribed, setupSubscription } from './channel.js';
import { prose } from './comments.js';
import { downloadJob } from './jobs.js';

const video = $('#video');
const list = [info,...data.related];
const saved = storage.get('saved', []);
const dismissed = storage.get('dismissed', []);
const date = info.timestamp ? new Date(info.timestamp * 1000) : null;
const exactDate = date?.toLocaleDateString('en-US', {month:'short',day:'numeric',year:'numeric'}) || '';
const views = info.view_count || 0;
const stats = $('#stats');
const description = info.description || '';

function save(item) {
  const added = toggleList(saved,'saved',item.id);
  toast(added ? 'Saved to Watch later' : 'Removed from Watch later');
  updateSave();
}

function updateSave() {
  $('#save span').textContent = saved.includes(info.id) ? 'Saved' : 'Save';
  $('#save').ariaPressed = String(saved.includes(info.id));
}
$('#save').onclick = () => save(info);
updateSave();

setupSubscription(info);
$('#subscribers').textContent = info.channel_follower_count != null
  ? compact(info.channel_follower_count) + ' subscribers' : info.uploader_id || '';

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

$('#share').onclick = () => share(info, video);
$('#more').onclick = () => {
  const download = menuItem('download','Download',data.sources[0].url);
  download.download = '';
  const options = [menuItem('save',saved.includes(info.id) ? 'Remove from Watch later' : 'Save to Watch later',() => save(info)),
    menuItem('save','Save to playlist',() => addToPlaylist(info)), download,menuItem('loop', video.loop ? 'Turn off loop' : 'Loop', () => setPlaybackMode(video.loop ? 'off' : 'loop'))];
  if (data.tracks.length) options.push(menuItem('cc','Show transcript',() => openPanel('Transcript')));
  menu($('#more'),...options,menuItem('keys','Keyboard shortcuts',shortcuts));
};

stats.title = [views.toLocaleString('en-US') + ' views',exactDate].join('  ');
const summary = $('#summary');
$('#description-text').append(prose(description));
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
if (data.needs_thumbnail) {
  downloadJob('/watch/' + encodeURIComponent(info.id) + '/thumbnail').catch(() => {});
}
if (info.chapters.length) {
  $('#chapter-list').append(el('h2','','Chapters'));
  for (const chapter of info.chapters) {
    $('#chapter-list').append(button(chapter.title,() => {
      seek(chapter.start_time);
      window.scrollTo({top:0,behavior:'smooth'});
    },'',el('span','',clock(chapter.start_time)),chapter.title));
  }
}
function expand(open) {
  stats.textContent = open ? stats.title : compact(views) + ' views  ' + (date ? ago(info.timestamp) : '');
  summary.hidden = $('#expand').hidden = open;
  $('#expanded').hidden = !open;
  $('#description').classList.toggle('open',open);
  $('#expand').ariaExpanded = String(open);
}
function fitSummary() {
  const first = description.split('\n')[0];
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
expand(false);
fitSummary();
document.fonts.ready.then(fitSummary);
new ResizeObserver(fitSummary).observe($('#details'));

function recommendation(item) {
  const thumbnail = el('span','thumb');
  if (item.thumbnail) {
    const img = el('img');
    img.alt = '';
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
  link.onclick = e => {
    if (e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    goTo(item);
  };
  const actions = button('More options for ' + item.title,() => {
    menu(actions,menuItem('save',saved.includes(item.id) ? 'Remove from Watch later' : 'Save to Watch later',() => save(item)),
      menuItem('save','Save to playlist',() => addToPlaylist(item)), menuItem('share','Share',() => share(item)), menuItem('close','Not interested',() => {
        toggleList(dismissed,'dismissed',item.id);
        recommendations();
      }));
  },'circle',icon('more','vertical'));
  return el('article','recommendation',link,actions);
}

const filters = $('#filters');
const byChannel = 'From ' + info.channel;
let topic = 'All';
function recommendations() {
  const items = data.related.filter(v => !dismissed.includes(v.id));
  setNext(data.playlist ? data.playlist.items[data.playlist.index + 1] : items[0]);
  const results = items.filter(v => topic === 'All' || v.topic === topic ||
    (topic === byChannel && v.channel === info.channel) || (topic === 'Downloads' && v.local));
  $('#recommendations').replaceChildren(...results.map(recommendation));
  for (const option of filters.children) option.ariaPressed = String(option.textContent === topic);
  if (dismissed.length) {
    $('#recommendations').append(button('Restore hidden videos',() => {
      dismissed.length = 0;
      storage.set('dismissed',dismissed);
      recommendations();
    },'pill'));
  }
}
const topics = new Set(['All']);
if (data.related.some(v => v.channel === info.channel)) topics.add(byChannel);
if (data.related.some(v => v.local)) topics.add('Downloads');
for (const item of data.related) if (item.topic) topics.add(item.topic);
for (const name of topics) {
  filters.append(button(name,event => {
    topic = name;
    recommendations();
    event.currentTarget.scrollIntoView({behavior:'smooth',block:'nearest',inline:'center'});
  }));
}
$('#topics').hidden = !data.related.length;
setupTopicScroll(filters);
recommendations();

function showList(name,items,empty='No videos here yet.') {
  const content = items.map(item => {
    const link = menuItem('play',item.title,item.url);
    link.onclick = e => {
      if (e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault();
      $('#dialog').close();
      if (item === info) window.scrollTo(0,0);
      else goTo(item);
    };
    return link;
  });
  modal(name,...(content.length ? content : [el('p','secondary',empty)]));
}
const watchLater = () => showList('Watch later',list.filter(v => saved.includes(v.id)));
const subscribed = () => {
  const subscriptions = storage.get('subscriptions', []);
  return list.filter(v => isSubscribed(subscriptions, v) ||
    (v.channel === info.channel && isSubscribed(subscriptions, info)));
};
function accountMenu(anchor) {
  menu(anchor,$('#account-options').content.cloneNode(true),
    menuItem('home','Home','/'),menuItem('download','Downloads',() => showList('Downloads',list.filter(v => v.local))),
    menuItem('bell','Subscriptions',() => showList('Subscriptions',subscribed())),
    menuItem('clock','Watch later', watchLater),menuItem('like','Liked videos',() =>
      showList('Liked videos',list.filter(v => storage.get('rating:' + v.id,0) === 1))),
    menuItem('keys','Keyboard shortcuts',shortcuts));
}
$('#nav').onclick = $('#account').onclick = e => accountMenu(e.currentTarget);
$('#notifications').onclick = () => showList('Latest from your subscriptions',
  subscribed().sort((a,b) => b.timestamp - a.timestamp),'Subscribe to a channel to see new videos here.');

setupHeader(list, matches => {
  showList('Search results', matches, 'No matching videos. Try a different title, channel or topic.');
});
