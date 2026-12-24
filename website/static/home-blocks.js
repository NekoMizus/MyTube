// Home already supplies one eligible card per video, in recommendation order.
const newest = (a,b) => (b.timestamp || 0) - (a.timestamp || 0);
const mostViewed = (a,b) => (b.view_count || 0) - (a.view_count || 0);
const fewest = field => (a,b) => (a[field] ?? Infinity) - (b[field] ?? Infinity);

function music(item) {
  return [item.topic, ...(item.tags || [])].some(term =>
    term && /^(music|music video|音楽)$/i.test(term.normalize('NFKC').trim()));
}

export function homeBlocks(blocks, {recent, byId, pageSize, creator, subscribed, plays}) {
  const history = new Map(recent.map((id, index) => [id, index]));
  const counts = new Map();
  const groups = new Map();
  const shorts = blocks.block_shorts?.mode;
  const include = item => !item.is_short || (shorts && (shorts !== 'unwatched' || !history.has(item.id)));

  function count(item) {
    if (!counts.has(item)) counts.set(item, history.has(item.id) ? plays(item.id) : 0);
    return counts.get(item);
  }

  const byPlays = (a,b) => count(b) - count(a);
  const byHistory = (a,b) => history.get(a.id) - history.get(b.id);
  const order = {
    latest:newest, popular:mostViewed, small:fewest('channel_follower_count'), low_views:fewest('view_count'),
    recent:byHistory, oldest:(a,b) => byHistory(b,a), plays:byPlays, listens:byPlays, least:(a,b) => byPlays(b,a)
  };

  // Pick once per render. On very small pages the blocks can span several
  // pages, so a one-video page doesn't permanently hide the later blocks.
  let featured;
  function select(items) {
    if (featured) return featured;
    featured = new Set();
    const limit = Math.min(8, Math.ceil(pageSize / 10));
    const followed = new Set();
    if (blocks.block_creators || blocks.block_subscriptions) {
      for (const item of items) if (subscribed(item)) followed.add(item);
    }
    const known = new Set();
    if (blocks.block_creators) {
      for (const id of recent) {
        const item = byId.get(id);
        if (item) known.add(creator(item));
      }
      for (const item of followed) known.add(creator(item));
    }

    function pick(key, matches) {
      const block = blocks[key];
      if (!block) return;
      const short = key === 'block_shorts';
      const pool = items.filter(item => !!item.is_short === short &&
        !featured.has(item) && matches(item) && (block.mode !== 'unwatched' || !history.has(item.id)));
      if (order[block.mode]) pool.sort(order[block.mode]);
      let taken = 0;
      for (const item of pool) {
        if (key === 'block_creators') {
          const owner = creator(item);
          if (!owner || known.has(owner)) continue;
          known.add(owner);
        }
        featured.add(item);
        groups.set(item, key);
        if (++taken === limit) break;
      }
    }

    pick('block_shorts', () => true);
    pick('block_music', music);
    pick('block_again', item => history.has(item.id));
    pick('block_creators', () => true);
    pick('block_subscriptions', item => followed.has(item));
    return featured;
  }

  function layout(items, all) {
    const regular = [];
    const rows = new Map();
    for (const item of items) {
      const key = item.is_short ? 'block_shorts' : groups.get(item);
      if (!key) regular.push(item);
      else {
        if (!rows.has(key)) rows.set(key, []);
        rows.get(key).push(item);
      }
    }
    // Explicit topic and sort selections retain their order.
    if (all && order[shorts]) rows.get('block_shorts')?.sort(order[shorts]);
    return {regular, rows};
  }

  return {include, select, layout, count};
}
