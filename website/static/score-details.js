import { homeScore } from './discovery.js';
import { incomingScore } from './score-navigation.js';
import { scoreBreakdown } from './ranking.js';
import { calculation, number, pointLabel } from './score.js';
import { $, button, el, feedSettings, icon } from './ui.js';

function contributor(video, score) {
  const thumbnail = el('span', 'thumb', icon('play'));
  if (/^\/(media|thumbnails)\//.test(video.thumbnail)) {
    const image = el('img');
    image.alt = '';
    image.loading = 'lazy';
    image.onerror = () => image.remove();
    image.src = video.thumbnail;
    thumbnail.append(image);
  }
  const reasons = score.related ? [video.channel] : [
    video.played && 'History', video.liked && 'Liked',
    number(100 * video.weight / score.total, 2) + '% weight'
  ].filter(Boolean);
  const title = el('strong', '', video.title);
  title.dir = 'auto';
  const text = el('span', 'rec-text grow', title, el('span', 'secondary', reasons.join(' · ')));
  const summary = el('summary', '', thumbnail, text, el('b', '', pointLabel(video.points, 4, true)), icon('chevron'));
  const details = el('details', 'score-video', summary);
  for (const [key, points] of scoreBreakdown(video.contributions, 'high')) {
    details.append(el('div', 'score-share', score.labels[key], el('b', '', number(points, 4, true))));
  }
  const link = el('a', '', 'Watch video');
  link.ariaLabel = 'Watch ' + video.title;
  link.href = '/watch?v=' + encodeURIComponent(video.id);
  details.append(link);
  return details;
}

function contributingVideos(score) {
  const {videos} = score;
  const section = el('section', 'score-videos', el('h3', '', 'Top contributing videos'));
  if (!videos.length) {
    section.append(el('p', 'secondary', 'No other videos added or subtracted points.'));
    return section;
  }
  section.append(el('p', 'secondary', 'Included in the rule totals below.'));
  let shown = 0;
  const more = button('Show more videos', () => show(10), 'score-more', icon('chevron'), 'Show more videos');
  function show(count) {
    const batch = videos.slice(shown, shown + count).map(video => contributor(video, score));
    section.append(...batch);
    if (shown) batch[0].querySelector('summary').focus({preventScroll:true});
    shown += batch.length;
    if (shown < videos.length) section.append(more);
    else more.remove();
  }
  show(3);
  return section;
}

function ruleTable(score) {
  const toggle = button('Show rule details', () => {
    const open = table.classList.toggle('detailed');
    toggle.ariaExpanded = String(open);
    toggle.ariaLabel = open ? 'Hide rule details' : 'Show rule details';
    toggle.textContent = open ? 'Hide details' : 'Show details';
  }, 'timestamp', 'Show details');
  toggle.ariaExpanded = 'false';
  const table = el('table', 'score-rules', el('caption', '', el('span', '', 'Recommendation rules', toggle)));
  const header = el('tr', '', el('th', '', 'Rule'), el('th', '', 'Weight × match'), el('th', '', 'Points'));
  const body = el('tbody');
  table.append(el('thead', '', header), body);
  const rows = scoreBreakdown(score.contributions, 'high');
  for (const key of Object.keys(score.labels)) {
    if (!score.contributions[key]) rows.push([key, 0]);
  }
  for (const [key, points] of rows) {
    body.append(el('tr', points ? '' : 'unmatched', el('th', '', score.labels[key]),
      el('td', '', calculation(points, score.weights[key], key)), el('td', '', number(points, 4, true))));
    const description = el('td', '', feedSettings.rule_descriptions[key]);
    description.colSpan = 3;
    body.append(el('tr', 'rule-description', description));
  }
  const total = el('th', '', 'Total');
  total.colSpan = 2;
  table.append(el('tfoot', '', el('tr', '', total, el('td', '', number(score.points, 4)))));
  return table;
}

function render(score, preview) {
  const content = $('#score-content');
  $('#score-total').textContent = pointLabel(score.points, 2);
  const source = preview ? 'Current Home score' : score.related ? 'Related videos' : 'Home';
  const rank = score.position && 'Ranked ' + score.position + ' of ' + score.count + ' by score';
  const {history, likes} = score.weights;
  const context = score.related ? ['Compared with the previous video'] : [
    history && 'Up to ' + history + (history === 1 ? ' recent play' : ' recent plays'),
    likes && 'Likes count ' + likes + '×'
  ];
  content.replaceChildren(el('p', 'secondary', [source, rank, ...context].filter(Boolean).join(' · ')));
  if (Object.keys(score.contributions).length) content.append(contributingVideos(score));
  else content.append(el('p', '', 'No rules added or subtracted points.'));
  if (Object.keys(score.labels).length) content.append(ruleTable(score));
}

export async function setupScoreDetails(id) {
  const details = $('#recommendation-score');
  const content = $('#score-content');
  const saved = await incomingScore(id);
  if (saved) $('#score-total').textContent = pointLabel(saved.points, 2);

  async function preview() {
    const status = el('p', 'secondary', 'Calculating your Home score…');
    status.setAttribute('role', 'status');
    content.replaceChildren(status);
    try {
      const score = await homeScore(id);
      if (score.message) status.textContent = score.message;
      else render(score, true);
    } catch {
      status.replaceChildren('Couldn’t load your Home score. ', button('Try again', preview, 'timestamp'));
    }
  }

  details.ontoggle = () => {
    if (!details.open || content.childElementCount) return;
    if (saved) render(saved, false);
    else preview();
  };
  if (details.open) details.ontoggle();
}
