import { $, feedSettings, el, button, icon, menu, menuItem, copy, storage, ago } from './ui.js';
import { sampleId } from './telemetry.js';
import { proseTokens } from './timed-comments.js';

function commentChanged(id, text) {
  if (feedSettings.tracking?.sentiment) {
    document.dispatchEvent(new CustomEvent('local-comment', {detail:{id, text}}));
  }
}

let data, info, postKey, posts, votes, seek, onChange;
let newest = false;
const all = button('Show all comments', () => $('#comments').classList.add('all'), 'pill');
all.id = 'all-comments';
$('#comments')?.append(all);
const lines = new ResizeObserver(entries => {
  for (const {target} of entries) {
    if (target.classList.contains('folded') && target.nextElementSibling) {
      target.nextElementSibling.hidden = target.scrollHeight <= target.clientHeight + 1;
    }
  }
});

export function prose(text, onSeek = seek) {
  const result = document.createDocumentFragment();
  let start = 0;
  for (const {token, index, time} of proseTokens(text)) {
    result.append(text.slice(start, index));
    if (time === null) {
      const link = el('a','',token);
      link.href = token;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      result.append(link);
    } else {
      result.append(button(token, () => {
        onSeek(time);
        window.scrollTo({top:0,behavior:'smooth'});
      },'timestamp'));
    }
    start = index + token.length;
  }
  result.append(text.slice(start));
  return result;
}

function editor(container, parent, done, existing) {
  const root = !parent;
  const field = el('textarea');
  field.placeholder = root ? 'Add a comment...' : 'Add a reply...';
  field.ariaLabel = field.placeholder;
  field.rows = 1;
  field.maxLength = 10000;
  field.value = existing?.text || '';
  const reset = () => {
    field.value = '';
    actions.hidden = true;
    field.blur();
    if (!root) container.remove();
  };
  const submit = button(existing ? 'Save' : root ? 'Comment' : 'Reply', () => {
    const text = field.value.trim();
    if (!text) return;
    if (existing) existing.text = text;
    else posts.unshift({
      id:sampleId(), author:'@You', parent:parent || 'root', timestamp:Date.now()/1000,
      text, local:true, avatar:'/static/avatar.svg'
    });
    storage.set(postKey, posts);
    commentChanged(existing?.id || posts[0].id, text);
    reset();
    done();
  },'pill blue');
  const actions = el('div','editor-actions',button('Cancel',reset,'pill cancel'),submit);
  actions.hidden = root;
  container.classList.add('editor');
  container.append(field,actions);
  field.oninput = () => submit.disabled = !field.value.trim();
  field.oninput();
  field.onfocus = () => actions.hidden = false;
  field.onkeydown = e => {
    if (e.key === 'Escape') reset();
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) submit.click();
  };
  if (!root) field.focus();
}

function avatar(row) {
  const letter = (row.author || '?').replace(/^@/,'').slice(0,1).toUpperCase();
  const node = el('span','avatar',letter);
  node.style.backgroundColor = 'hsl(' + (letter.charCodeAt(0) * 53 % 360) + ' 38% 40%)';
  const url = row.author_is_uploader ? info.avatar : row.avatar;
  if (url) {
    const image = el('img');
    image.loading = 'lazy';
    image.alt = '';
    image.onerror = () => image.remove();
    image.src = url;
    node.append(image);
  }
  return node;
}

function comment(row, replies, parentId) {
  const body = el('div','grow');
  const article = el('article','comment',avatar(row),body);
  article.id = 'comment-' + row.id;
  if (row.is_pinned) body.append(el('div','pinned secondary',icon('pin'),'Pinned by ' + info.channel));
  const name = el('strong',row.author_is_uploader ? 'creator' : '',row.author || 'Viewer');
  if (row.author_is_verified) name.append(icon('verified'));
  const when = row.local ? ago(row.timestamp) : row._time_text || ago(row.timestamp);
  const text = el('div','prose folded',prose(row.text || ''));
  body.append(el('div','byline',name,el('span','secondary',when)),text);
  const more = button('Read more', () => {
    more.textContent = text.classList.toggle('folded') ? 'Read more' : 'Show less';
    more.ariaLabel = more.textContent;
  },'read-more');
  if (row.text?.length > 90 || row.text?.split('\n').length > 4) {
    body.append(more);
    lines.observe(text);
  }

  const like = button('Like',() => vote(1),'circle',icon('like','vote'));
  const dislike = button('Dislike',() => vote(-1),'circle',icon('like','vote flip'));
  const count = el('span','secondary');
  function vote(type) {
    if (type) {
      votes[row.id] = votes[row.id] === type ? 0 : type;
      storage.set('votes:' + info.id, votes);
    }
    like.ariaPressed = String(votes[row.id] === 1);
    dislike.ariaPressed = String(votes[row.id] === -1);
    count.textContent = (row.like_count || 0) + Number(votes[row.id] === 1) || '';
  }
  vote();
  function compose(existing) {
    body.querySelector(':scope > .editor')?.remove();
    const form = el('div');
    actions.after(form);
    editor(form,parentId,() => renderComments(parentId),existing);
  }
  const actions = el('div','comment-actions',like,count,dislike,button('Reply',() => compose(),'pill'));
  if (row.is_favorited) {
    const heart = el('span','','❤️');
    heart.title = info.channel + ' liked this comment';
    actions.append(heart);
  }
  body.append(actions);
  const options = button('Comment actions',() => {
    const items = [menuItem('share','Copy comment link',() => copy(location.origin + info.url + '#comment-' + row.id))];
    if (row.local) {
      items.push(menuItem('','Edit',() => compose(row)),menuItem('close','Delete',() => {
        const keep = posts.filter(post => post.id !== row.id && post.parent !== row.id);
        for (const post of posts) {
          if (post.id === row.id || post.parent === row.id) {
            commentChanged(post.id);
          }
        }
        posts.splice(0,posts.length,...keep);
        storage.set(postKey, posts);
        renderComments(parentId);
      }));
    }
    menu(options,...items);
  },'circle',icon('more','vertical'));
  article.append(options);
  if (replies?.length) {
    const list = el('div','replies');
    list.hidden = true;
    const toggle = button('Show replies',() => {
      list.hidden = !list.hidden;
      if (!list.hidden && !list.childElementCount) list.append(...replies.map(r => comment(r,null,row.id)));
      toggle.ariaExpanded = String(!list.hidden);
      toggle.querySelector('svg').style.transform = list.hidden ? '' : 'rotate(-90deg)';
    }, 'pill replies-button',icon('chevron','vertical'),replies.length + (replies.length > 1 ? ' replies' : ' reply'));
    body.append(toggle,list);
  }
  return article;
}

export function renderComments(expandId) {
  const rows = posts.concat(data.comments);
  onChange(rows);
  $('#comment-count').textContent = rows.length.toLocaleString('en-US') + (rows.length === 1 ? ' Comment' : ' Comments');
  const roots = rows.filter(r => !r.parent || r.parent === 'root');
  const replies = new Map();
  for (const row of rows) {
    if (!row.parent || row.parent === 'root') continue;
    if (!replies.has(row.parent)) replies.set(row.parent, []);
    replies.get(row.parent).push(row);
  }
  if (newest) roots.sort((a,b) => b.timestamp - a.timestamp);
  lines.disconnect();
  all.hidden = roots.length < 3;
  $('#threads').replaceChildren(...roots.map(row => comment(row,replies.get(row.id),row.id)));
  if (expandId) document.getElementById('comment-' + expandId)?.querySelector('.replies-button')?.click();
}

$('#sort')?.addEventListener('click', () => {
  const choose = value => { newest = value; renderComments(); };
  menu($('#sort'),menuItem(!newest ? 'check' : '', 'Top comments', () => choose(false)),
       menuItem(newest ? 'check' : '', 'Newest first', () => choose(true)));
});
export function setupComments(page, onSeek, changed) {
  seek = onSeek;
  if (!$('#comments')) return;
  data = page;
  info = page.video;
  onChange = changed;
  postKey = 'posts:' + info.id;
  posts = storage.get(postKey, []);
  votes = storage.get('votes:' + info.id, {});
  $('#composer').replaceChildren();
  editor($('#composer'),null,renderComments);
  const target = data.comments.concat(posts).find(row => '#comment-' + row.id === location.hash);
  if (target) $('#comments').classList.add('all');
  renderComments(target?.parent);
  if (target) requestAnimationFrame(() => document.getElementById('comment-' + target.id)?.scrollIntoView({block:'center'}));
}
