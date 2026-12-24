import { api, submitWithApi } from './client.js';
import { $, data, toast } from './ui.js';
import { downloadJob } from './jobs.js';
import { addAvailability } from './availability.js';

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
  const status = list.querySelector('.list-info [role=status], .list-import [role=status]');
  const action = control.dataset.update;
  for (const item of controls) item.disabled = true;
  status.textContent = action === 'metadata' ? 'Updating playlist details…' : 'Loading videos and thumbnails…';
  try {
    const response = await downloadJob({kind:'playlist', playlist_id:list.dataset.id, action});
    if (!response.ok) {
      status.textContent = response.error || 'Reload to check your sign-in and permissions.';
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

$('#new-list')?.addEventListener('click', () => {
  const form = $('#create-playlist');
  form.hidden = !form.hidden;
  if (!form.hidden) form.querySelector('[name=title]').focus();
});
for (const form of document.querySelectorAll('.lists-page form[method=post]')) {
  submitWithApi(form, fields => {
    const path = list ? '/playlists/' + encodeURIComponent(list.dataset.id) : '/playlists';
    const action = fields.get('action');
    fields.delete('action');
    if (action === 'delete') {
      if (!confirm('Delete this playlist? Its videos will stay in the library.')) return;
      return {path, method:'DELETE'};
    }
    if (action === 'remove') return {path:path + '/items/' + fields.get('entry_id'), method:'DELETE'};
    if (action === 'add') return {path:path + '/items', method:'POST', json:{video_id:fields.get('video_id')}};
    return {path, method:list ? 'PATCH' : 'POST', json:Object.fromEntries(fields)};
  }, (data, task) => {
    if (!list) location.assign('/playlist?p=' + encodeURIComponent(data.id));
    else if (task.method === 'DELETE' && !task.path.includes('/items/')) location.assign('/playlist');
    else location.reload();
  });
}

const order = $('#list-order');
if (order) {
  const rows = $('.list-items ol');
  const mode = $('#order-mode');
  const message = order.querySelector('[role=status]');
  const save = $('#save-order');
  const all = [...rows.querySelectorAll('[data-entry]')];
  const records = new Map(data.videos.map(item => [item.entry_id, item]));
  const byId = new Map(all.map(row => [Number(row.dataset.entry), row]));
  const sequence = () => [...rows.querySelectorAll('[data-entry]')].map(row => Number(row.dataset.entry));
  let custom = mode.value === 'custom' ? sequence() : null;
  let dragged;
  function moved() {
    custom = sequence();
    mode.value = 'custom';
    message.textContent = 'Order changed. Save to keep this order.';
    for (const row of all) row.classList.remove('dragging');
  }
  for (const row of all) {
    const link = row.querySelector('.list-link');
    addAvailability(records.get(Number(row.dataset.entry)), link.querySelector('.list-cover'), link);
    row.querySelector('.move-up').onclick = event => {
      if (!row.previousElementSibling) return;
      rows.insertBefore(row, row.previousElementSibling);
      event.currentTarget.focus();
      moved();
    };
    row.querySelector('.move-down').onclick = event => {
      if (!row.nextElementSibling) return;
      row.nextElementSibling.after(row);
      event.currentTarget.focus();
      moved();
    };
    row.querySelector('.handle').ondragstart = event => {
      event.dataTransfer.setData('text/plain', row.dataset.entry);
      event.dataTransfer.effectAllowed = 'move';
      dragged = row;
      row.classList.add('dragging');
    };
    row.ondragover = event => {
      if (!dragged || dragged === row) return;
      event.preventDefault();
      const box = row.getBoundingClientRect();
      if (event.clientY < box.top + box.height / 2) row.before(dragged);
      else row.after(dragged);
    };
    row.ondrop = event => event.preventDefault();
    row.ondragend = () => {
      if (dragged) moved();
      dragged = null;
    };
  }
  mode.onchange = () => {
    let ids;
    if (mode.value === 'source') ids = data.source_order;
    else if (mode.value === 'inherit') ids = data.shared_order;
    else if (mode.value === 'custom') ids = custom ??= sequence();
    else {
      const field = mode.value === 'popular' ? 'view_count' : 'timestamp';
      const direction = mode.value === 'oldest' ? 1 : -1;
      ids = data.source_order.slice().sort((a, b) => {
        const left = records.get(a)[field];
        const right = records.get(b)[field];
        return left == null || right == null ? Number(left == null) - Number(right == null) : direction * (left - right);
      });
    }
    for (const id of ids) rows.append(byId.get(id));
    message.textContent = 'Previewing this order. Save to apply it.';
  };
  save.onclick = async () => {
    save.disabled = true;
    try {
      const response = await api('/playlists/' + encodeURIComponent(list.dataset.id) + '/order', {
        method:'PUT', json:{
          mode:mode.value, scope:order.dataset.scope, revision:Number(order.dataset.revision),
          entries:mode.value === 'custom' ? sequence() : []
        }
      });
      if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        message.textContent = result.error?.message || 'Couldn’t save. Reload to check for changes.';
        save.disabled = false;
        return;
      }
      location.reload();
    } catch {
      message.textContent = 'Couldn’t save. Reload to check for changes.';
      save.disabled = false;
    }
  };
}
