import { periods } from './telemetry.js';

// Each match is a fraction of the points assigned to that rule.
const normalized = term => term.normalize('NFKC').toLowerCase().trim();
const strength = (value, ceiling) => Math.min(1, Math.log1p(Math.max(0, value || 0)) / Math.log1p(ceiling));

export const creatorKey = item => item.unknown_channel ? null : item.channel_id || (item.uploader_id || item.channel)?.toLowerCase();

function features(item) {
  return {
    id: item.id,
    creator: creatorKey(item),
    keywords: new Set(normalized(item.title || '').match(/[\p{L}\p{N}]+/gu)),
    tags: new Set([...(item.tags || []), item.topic].filter(Boolean).map(normalized)),
    commenters: new Set(item.commenters),
    playlists: new Set(item.playlists),
    next: new Set(item.next_ids),
    duration: item.duration
  };
}

function overlap(a, b) {
  if (!a.size || !b.size) return 0;
  if (a.size > b.size) return overlap(b, a);
  let count = 0;
  for (const term of a) if (b.has(term)) count++;
  return count / (a.size + b.size - count);
}

function references(items, weights, state, current) {
  if (current) return [{...features(current), item:current, weight:1}];
  const recent = new Set(state.history.slice(0, weights.history || 0));
  const refs = [];
  for (const item of items) {
    const played = recent.has(item.id);
    const liked = state.liked.has(item.id) && !!weights.likes;
    const weight = Number(played) + (liked ? weights.likes : 0);
    if (weight) refs.push({...features(item), item, weight, played, liked});
  }
  return refs;
}

function similarity(candidate, refs, total) {
  const scores = {channel:0, keywords:0, tags:0, commenters:0, duration:0, playlists:0, next:0, novelty:0};
  for (const ref of refs) {
    if (ref.id === candidate.id) continue;
    const share = ref.weight / total;
    const channel = Number(!!ref.creator && ref.creator === candidate.creator);
    const keywords = overlap(ref.keywords, candidate.keywords);
    const tags = overlap(ref.tags, candidate.tags);
    scores.channel += share * channel;
    scores.keywords += share * keywords;
    scores.tags += share * tags;
    scores.novelty += share * (1 - Math.max(channel, keywords, tags));
    scores.commenters += share * overlap(ref.commenters, candidate.commenters);
    scores.playlists += share * Number(overlap(ref.playlists, candidate.playlists) > 0);
    scores.next += share * Number(ref.next.has(candidate.id));
    if (ref.duration > 0 && candidate.duration > 0) {
      scores.duration += share * Math.min(ref.duration, candidate.duration) / Math.max(ref.duration, candidate.duration);
    }
  }
  return scores;
}

function metrics(item, now) {
  const days = item.timestamp ? Math.max(0, now - item.timestamp) / 86400 : Infinity;
  return {
    recency: 30 / (30 + days),
    views: strength(item.view_count, 1e9),
    low_views: Number.isFinite(item.view_count) && item.view_count >= 0 ? 1 - strength(item.view_count, 1e4) : 0,
    like_count: strength(item.like_count, 1e7),
    like_ratio: item.view_count > 0 ? Math.min(1, (item.like_count || 0) / item.view_count) : 0,
    comments: strength(item.comment_count, 1e5),
    subscribers: strength(item.channel_follower_count, 1e8),
    easy: Number(!!item.local),
    velocity: strength(item.view_count / Math.max(days, 1), 1e6)
  };
}

function shuffleRange(items, start, end, random) {
  for (let i = end - 1; i > start; i--) {
    const j = start + Math.floor(random() * (i - start + 1));
    [items[i], items[j]] = [items[j], items[i]];
  }
}

export function shuffle(items, random = Math.random) {
  const result = items.slice();
  shuffleRange(result, 0, result.length, random);
  return result;
}

// Keep one order for this visit, including when a topic shows only part of a group.
export function homePages(ranked, weights, random = Math.random) {
  const {shuffle_count: groupSize, page_size: pageSize} = weights;
  const ordered = ranked.slice();
  let ready = weights.random || groupSize < 2 ? ranked.length : 0;
  return (page, include, compare, fromStart = false) => {
    let items = include ? ranked.filter(include) : ranked;
    const pages = Math.ceil(items.length / pageSize);
    page = Math.max(1, Math.min(page, pages));
    const end = Math.min(page * pageSize, items.length);
    if (compare) {
      items = items.slice().sort(compare);
    } else {
      // The last matching rank tells us which group must be shuffled for this page.
      const through = include && end ? ranked.indexOf(items[end - 1]) + 1 : end;
      while (ready < through) {
        const next = Math.min(ready + groupSize, ordered.length);
        shuffleRange(ordered, ready, next, random);
        ready = next;
      }
      items = include ? ordered.filter(include) : ordered;
    }
    return {page, pages, items:items.slice(fromStart ? 0 : (page - 1) * pageSize, end)};
  };
}

function weighted(values, weights) {
  let points = 0;
  const contributions = {};
  for (const [rule, value] of Object.entries(values)) {
    const amount = (weights[rule] || 0) * value;
    if (amount) contributions[rule] = amount;
    points += amount;
  }
  return {points, contributions};
}

export function createScorer(items, weights, state, current = null, now = Date.now() / 1000) {
  const refs = references(items, weights, state, current);
  const total = refs.reduce((sum, ref) => sum + ref.weight, 0);
  const seen = current ? null : new Set(state.history);
  const context = current ? null : periods(new Date(now * 1000));
  function score(item) {
    const values = {...metrics(item, now), ...similarity(features(item), refs, total)};
    if (!current) {
      values.subscribed = Number(state.subscribed.has(item.id));
      values.partial = Number(state.partial.has(item.id));
      values.unwatched = Number(!seen.has(item.id));
      for (const [key, signal] of Object.entries(item.signals || {})) {
        values[key] = Array.isArray(signal) ? signal[context[key]] || 0 : signal;
      }
    }
    return weighted(values, weights);
  }

  // Only trace individual comparisons for the video being opened. Keep the
  // original denominator, including any weight skipped by the self-match check.
  function explain(item, itemScore = score(item)) {
    const candidate = features(item);
    const videos = [];
    for (const ref of refs) {
      if (ref.id === item.id) continue;
      const result = weighted(similarity(candidate, [ref], total), weights);
      if (!Object.keys(result.contributions).length) continue;
      const {id, title, channel, thumbnail} = ref.item;
      videos.push({id, title, channel, thumbnail, played:ref.played, liked:ref.liked, weight:ref.weight, ...result});
    }
    videos.sort((a, b) => b.points - a.points);
    return {...itemScore, videos, total, related:!!current, weights};
  }
  return {score, explain};
}

export function rank(items, weights, state, current = null, now = Date.now() / 1000) {
  if (!current && weights.random) return shuffle(items);
  const {score, explain} = createScorer(items, weights, state, current, now);
  const scored = items.map(item => {
    const result = score(item);
    state.scores?.set(item, result);
    return {item, points:result.points};
  });
  const ranked = scored.sort((a, b) => b.points - a.points).map(row => row.item);
  if (state.explanations) {
    const details = item => ({
      ...explain(item, state.scores?.get(item)), position:ranked.indexOf(item) + 1, count:ranked.length
    });
    for (const item of ranked) state.explanations.set(item, details);
  }
  return ranked;
}

export function scoreBreakdown(contributions, detail) {
  const rows = Object.entries(contributions).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
  if (detail === 'low') return rows.slice(0, 1);
  if (detail === 'medium' && rows.length > 3) {
    const rest = rows.splice(3);
    rows.push(['other', rest.reduce((sum, [, points]) => sum + points, 0)]);
  }
  return rows;
}
