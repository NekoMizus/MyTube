import { $, data, info, el, icon, button, clock, compact, ago, menuItem, menu, modal, copy, toast, storage, search, shortcuts } from './ui.js';
import { seek, openPanel, goTo, setNext, setPlaybackMode } from './player.js';
import { prose } from './comments.js';

const video = $('#video');
const list = [info,...data.related];
const saved = storage.get('saved', []);
const subscriptions = storage.get('subscriptions', []);
const dismissed = storage.get('dismissed', []);
const channel = info.uploader_id || info.channel;
const date = info.timestamp ? new Date(info.timestamp * 1000) : null;
const exactDate = date?.toLocaleDateString('en-US', {month:'short',day:'numeric',year:'numeric'}) || '';
const views = info.view_count || 0;
const stats = $('#stats');
const description = info.description || '';

function toggleList(collection, key, value) {
  const index = collection.indexOf(value);
  if (index >= 0) collection.splice(index,1);
  else collection.push(value);
  storage.set(key,collection);
  return index === -1;
}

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

function subscribe() {
  const sub = $('#subscribe');
  const joined = subscriptions.includes(channel);
  sub.classList.toggle('white',!joined);
  sub.ariaPressed = String(joined);
  sub.replaceChildren(...(joined ? [icon('bell'),'Subscribed'] : ['Subscribe']));
}
$('#subscribe').onclick = () => {
  toggleList(subscriptions,'subscriptions',channel);
  subscribe();
};
subscribe();
$('#subscribers').textContent = info.channel_follower_count != null
  ? compact(info.channel_follower_count) + ' subscribers' : info.uploader_id || '';
$('#channel').onclick = () => showList(info.channel,list.filter(v => v.channel === info.channel));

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

function share(item) {
  const link = new URL(item.url,location.origin);
  const field = el('input');
  field.type = 'url';
  field.value = link.href;
  field.readOnly = true;
  field.ariaLabel = 'Video link';
  field.onclick = () => field.select();
  const row = el('div','copy-row',field,button('Copy',() => copy(field.value),'pill blue'));
  const options = [];
  if (item.id === info.id) {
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
$('#share').onclick = () => share(info);
$('#more').onclick = () => {
  const download = menuItem('download','Download',data.sources[0].url);
  download.download = '';
  const options = [menuItem('save',saved.includes(info.id) ? 'Remove from Watch later' : 'Save to Watch later',() => save(info)),
    download,menuItem('loop', video.loop ? 'Turn off loop' : 'Loop', () => setPlaybackMode(video.loop ? 'off' : 'loop'))];
  if (data.tracks.length) options.push(menuItem('cc','Show transcript',() => openPanel('Transcript')));
  menu($('#more'),...options,menuItem('keys','Keyboard shortcuts',shortcuts));
};

stats.title = [views.toLocaleString('en-US') + ' views',exactDate].join('  ');
const summary = $('#summary');
$('#description-text').append(prose(description));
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
      menuItem('share','Share',() => share(item)), menuItem('close','Not interested',() => {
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
  setNext(items[0]);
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
function arrows() {
  $('#topics>button:first-child').hidden = filters.scrollLeft < 2;
  $('#topics>button:last-child').hidden = filters.scrollLeft + filters.clientWidth >= filters.scrollWidth - 2;
}
$('#topics>button:first-child').onclick = () => filters.scrollBy(-200,0);
$('#topics>button:last-child').onclick = () => filters.scrollBy(200,0);
filters.onscroll = arrows;
new ResizeObserver(arrows).observe(filters);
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
const subscribed = () => list.filter(v => subscriptions.includes(v.uploader_id || v.channel) ||
  (v.channel === info.channel && subscriptions.includes(channel)));
function accountMenu(anchor) {
  menu(anchor,menuItem('home','Home','/'),menuItem('download','Downloads',() => showList('Downloads',list.filter(v => v.local))),
    menuItem('bell','Subscriptions',() => showList('Subscriptions',subscribed())),
    menuItem('clock','Watch later', watchLater),menuItem('like','Liked videos',() =>
      showList('Liked videos',list.filter(v => storage.get('rating:' + v.id,0) === 1))),
    menuItem('keys','Keyboard shortcuts',shortcuts));
}
$('#nav').onclick = $('#account').onclick = e => accountMenu(e.currentTarget);
$('#notifications').onclick = () => showList('Latest from your subscriptions',
  subscribed().sort((a,b) => b.timestamp - a.timestamp),'Subscribe to a channel to see new videos here.');
$('#create').onclick = () => {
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
    video.pause();
    modal(input.files[0].name,preview);
    $('#dialog').addEventListener('close', () => { preview.pause(); URL.revokeObjectURL(url); },{once:true});
  };
  modal('Add a video',menuItem('download','Download by YouTube video ID','/'),
    el('p','','Or preview a video from your device.'),el('br'),button('Select file',() => input.click(),'pill white'));
};

const query = $('#query');
const suggestions = $('#suggestions');
function matches() {
  const words = query.value.trim().toLowerCase().split(/\s+/);
  return list.filter(v => words.every(w => [v.title,v.channel,v.topic].join(' ').toLowerCase().includes(w)));
}
function closeSearch() {
  suggestions.hidden = true;
  $('header').classList.remove('searching');
  query.blur();
}
query.oninput = () => {
  suggestions.replaceChildren(...matches().slice(0,7).map(v => menuItem('search',v.title,v.url)));
  suggestions.hidden = !query.value || !suggestions.childElementCount;
};
query.onfocus = query.oninput;
query.onkeydown = event => {
  if (event.key === 'Escape') closeSearch();
  if (event.key === 'ArrowDown') suggestions.firstElementChild?.focus();
};
$('#search').onsubmit = e => {
  e.preventDefault();
  if (!query.value.trim()) return query.focus();
  closeSearch();
  showList('Search results',matches(),'No matching videos. Try a different title, channel or topic.');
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
