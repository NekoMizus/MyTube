import { $, button, el, icon, storage } from './ui.js';
import { channelUrl } from './channel.js';

const sidebar = $('#sidebar');
const drawer = $('#drawer');
const desktop = matchMedia('(min-width: 1200px)');
const docked = () => desktop.matches && !document.body.classList.contains('theater');

export function syncSidebar() {
  const compact = desktop.matches && storage.get('compact', false);
  document.body.classList.toggle('compact', compact);
  $('#nav').ariaExpanded = String(docked() ? !compact : drawer.open);
}

export function setupSidebar(shortcuts) {
  $('#nav').setAttribute('aria-controls', sidebar.id);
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
    drawer.close();
    syncSidebar();
  };
  syncSidebar();
  $('#help').onclick = () => {
    drawer.close();
    shortcuts();
  };
}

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
