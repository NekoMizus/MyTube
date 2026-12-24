import { scores } from './discovery.js';
import { scoreBreakdown } from './ranking.js';
import { clamp, el, feedSettings as settings } from './ui.js';

export function number(value, digits, signed = false) {
  const rounded = Number(value.toFixed(digits));
  if (!rounded && value) return (value < 0 ? '>-' : '<') + 1 / 10 ** digits;
  return (signed && rounded > 0 ? '+' : '') + rounded;
}

export function pointLabel(points, digits, signed = false) {
  const value = number(points, digits, signed);
  return value + (Math.abs(Number(value)) === 1 ? ' pt' : ' pts');
}

export function calculation(amount, weight, key) {
  if (key === 'creator_penalty' || key === 'tag_penalty') {
    const count = Math.round(-amount / weight);
    return '-' + weight + ' × ' + count + (count === 1 ? ' repeat' : ' repeats');
  }
  return weight + ' × ' + number(amount / weight * 100, 2) + '%';
}

function breakdown({points, contributions}) {
  const detail = settings.score_detail;
  const high = detail === 'high';
  const digits = high ? 4 : 2;
  const rows = scoreBreakdown(contributions, detail);
  const heading = el('span', 'score-row', 'Recommendation score', el('strong', '', pointLabel(points, digits)));
  const tip = el('span', 'score-tip', heading);
  if (!rows.length) tip.append('No rules added or subtracted points.');
  else if (detail === 'low') tip.append(el('span', 'score-hint', 'Biggest factor'));
  else if (high) tip.append(el('span', 'score-row score-hint', 'Rule', el('span', '', 'Weight × match'), el('span', '', 'Points')));
  for (const [key, amount] of rows) {
    const label = key === 'other' ? 'Other rules' : settings.rule_labels[key];
    const row = el('span', 'score-row', label);
    if (high) row.append(el('span', '', calculation(amount, settings.weights[key], key)));
    row.append(el('b', '', number(amount, digits, true)));
    tip.append(row);
  }
  return tip;
}

let openTip, hoverTimer;
function closeTip() {
  clearTimeout(hoverTimer);
  if (openTip) openTip.hidden = true;
  openTip = null;
}
window.addEventListener('scroll', closeTip);
window.addEventListener('resize', closeTip);
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && openTip) {
    closeTip();
    event.preventDefault();
  }
});

// Keep the badge inside the existing video link. Home has a separate keyboard link.
export function addScore(item, thumbnail, link) {
  const score = scores.get(item);
  if (!score) return;
  const badge = el('span', 'score-badge', pointLabel(score.points, 2));
  badge.title = '';
  badge.ariaHidden = 'true';
  const tip = breakdown(score);
  tip.id = 'score-' + item.id;
  tip.setAttribute('role', 'tooltip');
  tip.hidden = true;
  link.setAttribute('aria-describedby', tip.id);
  badge.append(tip);
  thumbnail.append(badge);

  function show(keyboard = false) {
    closeTip();
    const box = badge.getBoundingClientRect();
    const anchor = keyboard ? link.getBoundingClientRect() : box;
    const top = Math.min(box.top, anchor.top);
    const bottom = Math.max(box.bottom, anchor.bottom);
    const above = top - 8;
    const below = innerHeight - bottom - 8;
    tip.hidden = false;
    tip.style.maxHeight = Math.max(above, below) + 'px';
    tip.style.left = clamp(box.left, 8, innerWidth - tip.offsetWidth - 8) + 'px';
    tip.style.top = (tip.offsetHeight <= above ? top - tip.offsetHeight : bottom) + 'px';
    tip.scrollTop = 0;
    openTip = tip;
  }
  badge.onpointerenter = event => {
    if (event.pointerType !== 'touch') hoverTimer = setTimeout(show, 200);
  };
  badge.onpointerleave = () => {
    clearTimeout(hoverTimer);
    if (openTip === tip) closeTip();
  };
  // Let the browser scroll the focused card into view before positioning the tip.
  link.onfocus = () => requestAnimationFrame(() => {
    if (link.matches(':focus-visible')) show(true);
  });
  link.onkeydown = event => {
    if (openTip !== tip || tip.scrollHeight <= tip.clientHeight) return;
    if (event.key !== 'PageUp' && event.key !== 'PageDown') return;
    tip.scrollTop += (event.key === 'PageUp' ? -1 : 1) * tip.clientHeight;
    event.preventDefault();
  };
  link.onblur = () => { if (openTip === tip) closeTip(); };
}
