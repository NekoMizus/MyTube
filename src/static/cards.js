import { addScore } from './score.js';
import { attachVideoLink } from './score-navigation.js';
import { hideOptions } from './discovery.js';
import { el, icon, button, clock, compact, ago, menuItem, menu, storage, watchHistory } from './ui.js';
import { searchLink, share, toggleSaved, addToPlaylist, videoLink } from './browse.js';
import { channelUrl } from './directory.js';
import { directory } from './sidebar.js';

const { channels, owner, avatar } = directory;

export function videoCard(item, saved, feed, render, sourceLabel) {
  const thumbnail = el('span','thumb',icon('play'));
  if (item.thumbnail) {
    const image = el('img');
    image.alt = '';
    image.loading = 'lazy';
    image.onerror = () => image.remove();
    image.src = item.thumbnail;
    thumbnail.append(image);
  }
  if (item.is_short) thumbnail.append(el('span','duration short-badge',icon('shorts'),'Shorts'));
  else if (item.duration) {
    thumbnail.append(el('span','duration',clock(item.duration)));
    const position = storage.get('position:' + item.id, 0);
    if (position > 0) {
      const progress = el('span','progress');
      progress.style.width = Math.min(100, position / item.duration * 100) + '%';
      thumbnail.append(progress);
    }
  }
  const imageLink = el('a','cover',thumbnail);
  const url = videoLink(item);
  imageLink.href = (feed === 'search' ? searchLink(url) : url) + (item.is_short ? '' : '&play=1');
  if (!item.local) imageLink.title = 'Download and watch ' + item.title;
  imageLink.tabIndex = -1;
  imageLink.ariaHidden = 'true';
  const title = el('a','title',item.title);
  title.href = imageLink.href;
  title.title = imageLink.title || item.title;
  if (!item.is_short) attachVideoLink(item, imageLink, thumbnail);
  if (feed === 'home') {
    if (!item.is_short) attachVideoLink(item, title);
    addScore(item, thumbnail, title);
  }
  const author = el('a','author',item.channel);
  if (item.channel_is_verified) author.append(icon('verified'));
  const photo = el('a','',avatar(item));
  photo.tabIndex = -1;
  photo.ariaLabel = item.channel;
  if (!item.unknown_channel) {
    const page = channels.get(owner(item));
    author.href = photo.href = channelUrl(page?.layout === 'tabs' ? item : page || item);
  }

  const stats = [];
  if (item.view_count != null) stats.push(compact(item.view_count) + (item.view_count === 1 ? ' view' : ' views'));
  if (item.timestamp) stats.push(ago(item.timestamp));
  const caption = el('div','caption',el('h2','',title));
  const counts = el('div','counts',stats.join(' • '));
  if (feed === 'search') {
    caption.append(counts,el('div','result-author',photo,author));
    if (item.local) caption.append(el('span','downloaded',icon('check'),'Downloaded'));
  } else if (sourceLabel) {
    caption.append(el('div', 'upload-source', sourceLabel), counts);
  } else caption.append(author,counts);

  const saveLabel = () => saved.includes(item.id) ? 'Remove from Watch later' : 'Save to Watch later';
  function save() {
    toggleSaved(saved, item);
    if (feed === 'saved' || feed === 'search') render();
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
      menuItem('save','Save to playlist',() => addToPlaylist(item)), menuItem('share','Share',() => share({...item,url}))];
    if (item.is_short) options.push(menuItem('play','Watch as video',item.url + '&play=1'));
    if (feed === 'home') {
      options.push(...hideOptions(item, render));
    } else if (feed === 'history') {
      options.push(menuItem('close','Remove from history',() => {
        watchHistory.remove(item.id);
        render();
      }));
    }
    menu(actions, ...options);
  }, 'circle',icon('more','vertical'));
  const byline = el('div','byline',caption,actions);
  if (feed !== 'search') byline.prepend(photo);
  return el('article','video-card',imageLink,quickSave,byline);
}
