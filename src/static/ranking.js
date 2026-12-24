import { periods } from './telemetry.js';

// Each match is a fraction of the points assigned to that rule.
const normalized = term => term.normalize('NFKC').toLowerCase().trim();
const strength = (value, ceiling) => Math.min(1, Math.log1p(Math.max(0, value || 0)) / Math.log1p(ceiling));

export const creatorKey = item => item.unknown_channel ? null : item.channel_id || (item.uploader_id || item.channel)?.toLowerCase();

function tagKeys(item) {
  return new Set([...(item.tags || []), item.topic].filter(Boolean).map(normalized).filter(Boolean));
}

function features(item) {
  return {
    id: item.id,
    creator: creatorKey(item),
    keywords: new Set(normalized(item.title || '').match(/[\p{L}\p{N}]+/gu)),
    tags: tagKeys(item),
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

function usesDiversity(weights) {
  return weights.diversity && (weights.creator_penalty || weights.tag_penalty);
}

// Only commit the winners. The remaining candidates keep their base scores and
// base order so each new group can be compared with the last ten groups.
function diversityPass(ranked, weights, scores) {
  const size = weights.shuffle_count || 1;
  const windowSize = size * 10;
  const tags = new WeakMap();
  const creatorRate = Math.round((weights.creator_penalty || 0) * 100);
  const tagRate = Math.round((weights.tag_penalty || 0) * 100);
  return start => {
    const creators = new Map(), repeats = new Map();
    function count(map, key) {
      const previous = map.get(key) || 0;
      map.set(key, previous + 1);
      return previous;
    }
    const candidates = [];
    const end = Math.min(start + windowSize, ranked.length);
    for (let i = Math.max(0, start - windowSize); i < end; i++) {
      const item = ranked[i];
      const creator = creatorRate && creatorKey(item);
      const sameCreator = creator ? count(creators, creator) : 0;
      let sharedTags = 0;
      if (tagRate) {
        if (!tags.has(item)) tags.set(item, tagKeys(item));
        for (const tag of tags.get(item)) sharedTags += count(repeats, tag);
      }
      if (i < start) continue;
      // Combine hundredths before subtracting so equal deductions stay tied.
      const creatorPenalty = sameCreator * creatorRate;
      const tagPenalty = sharedTags * tagRate;
      const points = scores.get(item).points - (creatorPenalty + tagPenalty) / 100;
      candidates.push({item, points, creatorPenalty, tagPenalty});
    }
    const winners = candidates.slice().sort((a, b) => b.points - a.points).slice(0, size);
    const selected = new Set();
    let index = start;
    for (const {item, points, creatorPenalty, tagPenalty} of winners) {
      const result = scores.get(item);
      result.points = points;
      if (creatorPenalty) result.contributions.creator_penalty = -creatorPenalty / 100;
      if (tagPenalty) result.contributions.tag_penalty = -tagPenalty / 100;
      selected.add(item);
      ranked[index++] = item;
    }
    for (const candidate of candidates) {
      if (!selected.has(candidate.item)) ranked[index++] = candidate.item;
    }
    return selected;
  };
}

// Keep one order for this visit, including when a topic shows only part of a group.
export function homePages(ranked, weights, random = Math.random, adjustGroup) {
  const groupSize = weights.shuffle_count || 1;
  const pageSize = weights.page_size;
  const ordered = weights.random || (!adjustGroup && groupSize === 1) ? ranked : [];
  // Diversity mutates the rank order as each page loads. Keep the same
  // starting order for block selection on redraws and manual page changes.
  const initial = adjustGroup ? ranked.slice() : ranked;
  return (page, include, compare, fromStart = false, selectBlocks) => {
    const candidates = include ? initial.filter(include) : initial;
    const total = candidates.length;
    const featured = selectBlocks?.(candidates);
    const pages = Math.ceil(total / pageSize);
    page = Math.max(1, Math.min(page, pages));
    const end = Math.min(page * pageSize, total);
    // An explicit sort can display any candidate, so finalize its scores first.
    const needed = compare ? (adjustGroup ? total : 0) : end;
    let matches = include ? ordered.filter(include).length : ordered.length;
    // A block can bring a video forward from a later group. Finalize its
    // diversity score before showing it, without changing the original rank.
    const pending = adjustGroup && featured?.size ? new Set(featured) : null;
    if (pending) for (const item of ordered) pending.delete(item);
    while ((matches < needed || pending?.size) && ordered.length < ranked.length) {
      const start = ordered.length;
      adjustGroup?.(start);
      const next = Math.min(start + groupSize, ranked.length);
      for (let i = start; i < next; i++) {
        ordered.push(ranked[i]);
        pending?.delete(ranked[i]);
        if (!include || include(ranked[i])) matches++;
      }
      shuffleRange(ordered, start, next, random);
    }
    let items = compare ? ranked : ordered;
    if (include) items = items.filter(include);
    if (compare) {
      items = items.slice().sort(compare);
    }
    if (featured?.size) items = [...featured, ...items.filter(item => !featured.has(item))];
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

function createRanking(items, weights, state, current, now) {
  if (!current && weights.random) return {ranked:shuffle(items)};
  const diverse = !current && usesDiversity(weights);
  const scores = state.scores || (diverse ? new WeakMap() : null);
  const {score, explain} = createScorer(items, weights, state, current, now);
  const scored = items.map(item => {
    const result = score(item);
    scores?.set(item, result);
    return {item, points:result.points};
  });
  const ranked = scored.sort((a, b) => b.points - a.points).map(row => row.item);
  if (state.explanations) {
    const details = item => ({
      ...explain(item, scores?.get(item)), position:ranked.indexOf(item) + 1, count:ranked.length
    });
    for (const item of ranked) state.explanations.set(item, details);
  }
  return {ranked, adjustGroup:diverse ? diversityPass(ranked, weights, scores) : null};
}

export function rankedHomePages(items, weights, state, random = Math.random) {
  const {ranked, adjustGroup} = createRanking(items, weights, state);
  return homePages(ranked, weights, random, adjustGroup);
}

export function rank(items, weights, state, current = null, now = Date.now() / 1000) {
  const {ranked, adjustGroup} = createRanking(items, weights, state, current, now);
  if (adjustGroup) {
    for (let start = 0; start < ranked.length; start += weights.shuffle_count || 1) adjustGroup(start);
  }
  return ranked;
}

// A direct visit only needs groups through the one containing this video.
export function explainHome(items, item, weights, state) {
  if (!usesDiversity(weights)) return createScorer(items, weights, state).explain(item);
  const explanations = new WeakMap();
  const {ranked, adjustGroup} = createRanking(items, weights, {...state, explanations});
  for (let start = 0; start < ranked.length; start += weights.shuffle_count || 1) {
    if (adjustGroup(start).has(item)) break;
  }
  return explanations.get(item)(item);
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
