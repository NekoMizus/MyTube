import { $, data, menu, menuItem, search, toast } from './ui.js';
import { setupHeader } from './browse.js';
import { downloadJob } from './jobs.js';

setupHeader(data.videos);
$('#account').onclick = () => menu($('#account'), $('#account-options').content.cloneNode(true));
$('#nav').onclick = () => menu($('#nav'), menuItem('home','Home','/'), menuItem('save','Playlists','/playlist'),
  menuItem('clock','Watch later','/?feed=saved'), menuItem('history','History','/?feed=history'));
$('#notifications').onclick = () => location.assign('/?feed=subscriptions');
document.addEventListener('keydown', event => {
  if (event.key === '/' && !event.target.matches('input,textarea,select')) {
    event.preventDefault();
    search();
  }
});

$('#open-list')?.addEventListener('submit', event => {
  event.preventDefault();
  const raw = event.currentTarget.elements.p.value.trim();
  let site = $('#list-source').value;
  let id = raw;
  try {
    const url = new URL(raw);
    if (/^(?:www\.|m\.|music\.)?youtube\.com$/.test(url.hostname)) {
      id = url.searchParams.get('list');
      site = 'yt';
    } else if (/^(?:www\.)?nicovideo\.jp$/.test(url.hostname)) {
      id = url.pathname.match(/\/mylist\/(\d+)\/?$/)?.[1];
      site = 'nv';
    }
  } catch { /* An ID can be entered directly. */ }
  if (!id || !(site === 'yt' ? /^[\w-]{1,128}$/ : /^\d{1,18}$/).test(id)) {
    return toast('Enter a playlist URL or ID for this source.');
  }
  location.assign('/playlist?' + new URLSearchParams({[site]: id}));
});

const list = $('#playlist');
const controls = document.querySelectorAll('[data-update]');
async function update(control) {
  const status = list.querySelector('[role=status]');
  const action = control.dataset.update;
  for (const item of controls) item.disabled = true;
  status.textContent = action === 'metadata' ? 'Updating playlist details…' : 'Loading videos and thumbnails…';
  try {
    const response = await downloadJob('/playlist/' + list.dataset.id + '/' + action);
    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      status.textContent = result.error || 'Reload to check your sign-in and permissions.';
    } else {
      location.replace('/playlist?p=' + encodeURIComponent(list.dataset.id));
      return;
    }
  } catch {
    status.textContent = 'Connection lost. Check your download queue.';
  }
  for (const item of controls) item.disabled = item.hidden = false;
}
for (const control of controls) {
  control.onclick = () => update(control);
  if (control.dataset.update === 'discover') update(control);
}
