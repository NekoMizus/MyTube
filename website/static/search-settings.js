import { $, button, el, icon, modal, searchHistory, storagePrefix } from './ui.js';

const pause = $('#pause-search-history');
const clear = $('#clear-search-history');
const list = $('#recent-searches');

function renderPause() {
  const paused = searchHistory.paused;
  pause.replaceChildren(icon(paused ? 'play' : 'pause'), paused ? 'Resume history' : 'Pause history');
  $('#search-history-status').textContent = paused
    ? 'Search history is paused. New searches won’t be saved in this browser.'
    : 'This browser saves your last 100 distinct searches for this account.';
}

function renderList() {
  const recent = searchHistory.recent;
  clear.disabled = !recent.length;
  $('#empty-search-history').hidden = !!recent.length;
  list.replaceChildren(...recent.map((query, index) => {
    const repeat = button('Search again for ' + query, null, 'grow', icon('history'), query);
    repeat.name = 'q';
    repeat.value = query;
    const remove = button('Remove ' + query + ' from search history', () => {
      searchHistory.remove(query);
      renderList();
      const next = list.children[index] || list.lastElementChild;
      (next?.querySelector('.circle') || pause).focus();
    }, 'circle', icon('close'));
    remove.type = 'button';
    remove.title = 'Remove from search history';
    return el('li', '', repeat, remove);
  }));
}

list.closest('form').onsubmit = event => searchHistory.record(event.submitter.value);
pause.onclick = () => {
  searchHistory.paused = !searchHistory.paused;
  renderPause();
};
clear.onclick = () => {
  const cancel = button('Cancel', () => $('#dialog').close(), 'pill');
  const confirm = button('Clear all', () => {
    $('#dialog').close();
    searchHistory.clear();
    renderList();
    pause.focus();
  }, 'pill white');
  modal('Clear search history?',
    el('p', '', 'This removes all saved searches for this account in this browser. You can’t undo this.'),
    el('div', 'buttons', cancel, confirm));
  cancel.focus();
};

function render() {
  renderPause();
  renderList();
}
render();
$('#search-history').hidden = false;
window.addEventListener('pageshow', event => { if (event.persisted) render(); });
window.addEventListener('storage', event => {
  if (!event.key || event.key === storagePrefix + 'searchHistory') renderList();
  if (!event.key || event.key === storagePrefix + 'searchHistoryPaused') renderPause();
});
