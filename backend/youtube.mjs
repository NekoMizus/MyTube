// Read-only adapter from YouTube.js nodes to the public subset used by MyTube.
import { Innertube, Log } from 'youtubei.js';
import { writeFile } from 'node:fs/promises';
import { json } from 'node:stream/consumers';
import { setTimeout as sleep } from 'node:timers/promises';

Log.setLevel(Log.Level.ERROR);
const [kind, key, mode] = process.argv.slice(2);
const { cookie, query, delay } = await json(process.stdin);

// YouTube.js can start multiple lookups together. Serialize these within the job.
let pending = Promise.resolve();
let nextRequest = 0;
let busy = false;
function queuedFetch(...args) {
  const request = pending.then(async () => {
    if (busy) throw new Error('Source busy');
    const remaining = nextRequest - performance.now();
    if (remaining > 0) await sleep(Math.ceil(remaining));
    nextRequest = performance.now() + delay * 1000;
    const response = await fetch(...args);
    if (response.status === 429 || response.status === 503) {
      busy = true;
      await writeFile('retry-after', response.headers.get('Retry-After') || '');
      await response.body?.cancel();
      throw new Error('Source busy');
    }
    return response;
  });
  pending = request.catch(() => {});
  return request;
}

const yt = await Innertube.create({ cookie, retrieve_player: false, lang: 'en', location: 'US',
  fetch: delay === undefined ? undefined : queuedFetch });

function count(value) {
  const match = String(value).replaceAll(',', '').match(/([\d.]+)\s*([KMB])?/i);
  if (!match) return;
  return Math.round(Number(match[1]) * ({K: 1e3, M: 1e6, B: 1e9}[match[2]?.toUpperCase()] || 1));
}

function parts(metadata) {
  return (metadata?.metadata_rows || []).flatMap(row => row.metadata_parts?.map(part => part.text) || []);
}

function listing(item) {
  const id = item.video_id || item.content_id || item.on_tap_endpoint?.payload?.videoId || item.id;
  if (!/^[\w-]{11}$/.test(id)) return;
  const fields = parts(item.metadata?.metadata);
  const avatar = item.metadata?.image?.renderer_context?.command_context?.on_tap?.payload;
  const owner = fields.find(part => part?.endpoint?.payload?.browseId) || (avatar?.browseId && fields[0]);
  const creator = owner?.endpoint?.payload || avatar;
  const title = item.title || item.metadata?.title || item.overlay_metadata?.primary_text;
  const views = item.view_count || item.views || item.overlay_metadata?.secondary_text || fields.find(part => /views/i.test(part)) ||
    fields.find(part => part !== owner && /^[\d,.]+[KMB]?$/i.test(part));
  const age = String(item.published || fields.find(part => /ago/i.test(part)));
  const ago = age.match(/(\d+)\s*(second|minute|hour|day|week|month|year|s|m|h|d|w|mo|y)s? ago/);
  const units = {second:1, minute:60, hour:3600, day:86400, week:604800, month:2592000, year:31536000,
    s:1, m:60, h:3600, d:86400, w:604800, mo:2592000, y:31536000};
  return {
    id, title: title?.toString(), channel: item.author?.name || owner?.toString(),
    is_short: item.content_type === 'SHORT' || ['ShortsLockupView', 'ReelItem'].includes(item.type) || undefined,
    channel_id: item.author?.id || creator?.browseId, uploader_id: creator?.canonicalBaseUrl?.replace(/^\//, ''),
    thumbnails: item.thumbnails || item.thumbnail || item.content_image?.image,
    duration: item.duration?.seconds, view_count: count(views),
    timestamp: ago ? Math.floor(Date.now() / 1000) - Number(ago[1]) * units[ago[2]] : undefined
  };
}

async function entries(page, field, convert = listing) {
  const results = [];
  if (mode === 'metadata') return results;
  while (page) {
    const items = page[field];
    const rows = items.map(convert).filter(Boolean);
    if (items.length && !rows.length) throw new Error('Unrecognized listing');
    results.push(...rows);
    if (!page.has_continuation) break;
    page = await page.getContinuation();
  }
  return results;
}

function playlistCard(item) {
  const id = item.content_id || item.id;
  const title = item.title || item.metadata?.title;
  if (!id || !title) return;
  const thumbnail = item.content_image?.primary_thumbnail;
  const badge = thumbnail?.overlays?.flatMap(overlay => overlay.badges || []).find(b => /videos?/i.test(b.text));
  return {id, title:title.toString(), creator:item.author?.name,
    thumbnails:item.thumbnails || thumbnail?.image, playlist_count:count(item.video_count || badge?.text)};
}

async function channel() {
  const id = key.match(/\/channel\/(UC[\w-]{22})$/)?.[1] || (await yt.resolveURL(key)).payload.browseId;
  if (!/^UC[\w-]{22}$/.test(id)) throw new Error('Unknown channel');
  const profile = await yt.getChannel(id);
  const meta = profile.metadata;
  if (mode === 'playlists') {
    const cards = profile.has_playlists ? await entries(await profile.getPlaylists(), 'playlists', playlistCard) : [];
    cards.push(...profile.playlists.map(playlistCard).filter(Boolean));
    for (const shelf of profile.shelves) {
      const browse = shelf.endpoint?.payload?.browseId;
      if (browse?.startsWith('VL') && shelf.title) cards.push({id:browse.slice(2), title:shelf.title.toString()});
    }
    return {channel_id:meta.external_id || id, entries:cards};
  }
  const header = profile.header?.content;
  const videos = [];
  for (const [present, get] of [['has_videos', 'getVideos'], ['has_shorts', 'getShorts'], ['has_live_streams', 'getLiveStreams']]) {
    if (mode === 'shorts' && get !== 'getShorts') continue;
    if (mode === 'metadata' || !profile[present]) continue;
    const rows = await entries(await profile[get](), 'videos');
    if (get === 'getShorts') for (const row of rows) row.is_short = true;
    videos.push(...rows);
  }
  const avatar = meta.avatar?.[0] || meta.thumbnail?.[0];
  const banner = header?.banner?.image?.[0] || profile.header?.banner?.[0];
  return {
    channel_id: meta.external_id || id, channel: meta.title, description: meta.description,
    uploader_id: meta.vanity_channel_url?.split('/').pop(),
    channel_follower_count: count(parts(header?.metadata).find(part => /subscribers/i.test(part))),
    thumbnails: [avatar && {...avatar, id:'avatar_uncropped'}, banner && {...banner, id:'banner_uncropped'}].filter(Boolean),
    entries: videos
  };
}

async function playlist() {
  const page = await yt.getPlaylist(key);
  return {id: key, title: page.info.title, description: page.info.description,
    channel: page.info.author?.name, channel_id: page.info.author?.id, view_count: count(page.info.views),
    entries: await entries(page, 'items')};
}

async function search() {
  const page = await yt.search(query, {type: 'video'});
  return {entries: page.videos.map(listing).filter(Boolean)};
}

async function video() {
  const page = await yt.getInfo(key);
  const meta = page.basic_info;
  if (!meta.title || meta.id !== key) throw new Error('Unknown video');
  const owner = page.secondary_info?.owner;
  const format = page.streaming_data?.adaptive_formats?.find(row => row.width && row.height);
  return {
    id: meta.id, title: meta.title, description: meta.short_description,
    width: format?.width, height: format?.height,
    channel: meta.channel?.name || meta.author, channel_id: meta.channel?.id || meta.channel_id,
    channel_is_verified: owner?.author?.is_verified, channel_follower_count: count(owner?.subscriber_count),
    duration: meta.duration, upload_date: meta.upload_date?.slice(0,10).replaceAll('-', ''),
    view_count: meta.view_count, like_count: meta.like_count, comment_count: count(page.comments_entry_point_header?.comment_count),
    topic: meta.category, tags: meta.keywords || meta.tags, thumbnails: meta.thumbnail,
    related: (page.watch_next_feed || []).map(listing).filter(Boolean)
  };
}

const output = await ({ channel, playlist, video, search })[kind]();
await writeFile('metadata.json', JSON.stringify(output), {flag: 'wx'});
