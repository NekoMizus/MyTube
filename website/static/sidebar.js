import { $, button, data, el, icon, info, search, shortcuts, storage } from './ui.js';
import { channelDirectory, channelUrl } from './directory.js';

const sidebar = $('#sidebar');
const drawer = $('#drawer');
const desktop = matchMedia('(min-width: 1200px)');
const docked = () => desktop.matches && !document.body.matches('.theater, .drawer-only');

export function syncSidebar() {
  const compact = desktop.matches && storage.get('compact', false);
  document.body.classList.toggle('compact', compact);
  $('#nav').ariaExpanded = String(docked() ? !compact : drawer.open);
}

function setupSidebar() {
  $('#nav').onclick = () => {
    if (docked()) {
      storage.set('compact', !document.body.classList.contains('compact'));
    } else {
      drawer.append(sidebar);
      drawer.showModal();
    }
    syncSidebar();
  };
  $('#drawer button').onclick = () => drawer.close();
  drawer.onclick = event => {
    if (event.target === drawer) drawer.close();
  };
  drawer.onclose = () => {
    if (drawer.open) return;
    drawer.after(sidebar);
    syncSidebar();
  };
  desktop.onchange = () => {
    if (docked()) drawer.close();
    syncSidebar();
  };
  syncSidebar();
  $('#help').onclick = () => {
    drawer.close();
    shortcuts();
  };
}

// The player handles these keys itself, including when in full screen.
if (!info) document.addEventListener('keydown', event => {
  if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey || event.altKey ||
      event.target.isContentEditable || event.target.matches('input,textarea,select') || $('dialog[open]')) return;
  if (event.key === '/' && $('#query')) search();
  else if (event.key === '?') shortcuts();
  else return;
  event.preventDefault();
});

export function renderChannels({ channel, channels, avatar }) {
  const channelList = $('#channels');
  channelList.replaceChildren(channelList.querySelector('h2'));
  channelList.hidden = !channels.size;
  for (const [key, item] of channels) {
    const link = el('a','',avatar(item),el('span','name',item.channel));
    link.href = channelUrl(item);
    if (key === channel) link.setAttribute('aria-current','page');
    channelList.append(link);
  }
  if (channels.size > 6) {
    const more = button('Show more', () => {
      channelList.classList.toggle('expanded');
      updateLabel();
    }, '',icon('chevron'), 'Show more');
    function updateLabel() {
      const open = channelList.classList.contains('expanded');
      more.ariaExpanded = String(open);
      more.ariaLabel = more.lastChild.textContent = open ? 'Show less' : 'Show more';
    }
    updateLabel();
    channelList.append(more);
  }
}

function pageDirectory() {
  if (info) return channelDirectory(data.channels, [info, ...data.related]);
  if ($('#home') || $('#shorts')) {
    const channel = new URLSearchParams(location.search).get('channel')?.trim();
    return channelDirectory(data.channels, data.videos, channel);
  }
  const { channels, creators } = JSON.parse($('#sidebar-data').textContent);
  return channelDirectory(channels, creators);
}

setupSidebar();
const autoMini = $('#auto-mini');
if (autoMini) {
  $('#playback-settings').hidden = false;
  autoMini.checked = storage.get('autoMini', false) === true;
  autoMini.onchange = () => storage.set('autoMini', autoMini.checked);
}
export const directory = pageDirectory();
renderChannels(directory);
