import { $, data, info, el, clock } from './ui.js';
import { setupTabs } from './search-tabs.js';
import { prose } from './comments.js';

function stats(item) {
  const date = item.timestamp ? new Date(item.timestamp * 1000) : null;
  const exactDate = date?.toLocaleDateString('en-US', {month:'short',day:'numeric',year:'numeric',
    timeZone:data.alternates.length ? 'UTC' : undefined});
  return [item.view_count != null && item.view_count.toLocaleString('en-US') + ' views', exactDate].filter(Boolean).join('  ');
}

function facts(item) {
  const metrics = [item.duration && clock(item.duration), item.height && item.height + 'p', item.language,
    item.like_count != null && item.like_count.toLocaleString('en-US') + ' likes',
    item.comment_count != null && item.comment_count.toLocaleString('en-US') + ' comments'];
  const details = el('div', 'grow', el('strong', '', item.title),
    el('div', '', [item.channel, item.uploader_id || item.channel_id].filter(Boolean).join(' · ')),
    el('div', 'secondary', metrics.filter(Boolean).join(' · ')),
    el('div', 'secondary', [item.topic, ...(item.tags || [])].filter(Boolean).join(' · ')));
  if (!item.thumbnail) return [details];
  const image = el('img');
  image.alt = '';
  image.src = item.thumbnail;
  image.loading = 'lazy';
  return [image, details];
}

if (data.alternates.length) {
  setupTabs([...document.querySelectorAll('#source-tabs button')]);
  data.alternates.forEach((item, index) => {
    const panel = $('#source-' + (index + 1));
    panel.querySelector('.source-facts').append(...facts(item));
    panel.querySelector('.source-stats').textContent = stats(item);
    panel.querySelector('.prose').append(prose(item.description || 'No description available.'));
  });
}

export function renderMetadata() {
  $('#source-0 .source-facts')?.replaceChildren(...facts(info));
  $('#stats').title = stats(info);
}
