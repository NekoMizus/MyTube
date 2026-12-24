import { $, closeMenu, el, info, storage, storagePrefix } from './ui.js';

// The watch document owns playback throughout. Only replace the browsing
// document, so seeking, buffering, loops and timers all keep their state.
export function setupMiniplayer(setMini) {
  const video = $('#video');
  const resumeKey = storagePrefix + 'miniPage';
  let watch, frame;
  const active = () => document.body.classList.contains('mini');
  const enabled = () => info.local && (active() || storage.get('autoMini', false) === true);
  const canBrowse = url => url.origin === location.origin &&
    /^\/(?:$|settings(?:\/|$)|playlist(?:\/|$)|clips$)/.test(url.pathname);

  function expand(push = true) {
    if (frame) {
      frame.remove();
      frame = null;
      document.body.classList.remove('browsing');
      document.title = watch.title;
      if (push) history.pushState(watch.state, '', watch.url);
    }
    setMini(false);
    $('#player').focus({preventScroll:true});
  }

  function follow(event, url) {
    if (!canBrowse(url)) {
      // A new video or a change of account takes over the whole tab.
      if (frame && url.origin === location.origin) {
        event.preventDefault();
        location.assign(url);
      }
      return;
    }
    event.preventDefault();
    browse(url);
  }

  function listen(doc) {
    doc.addEventListener('click', event => {
      if (event.defaultPrevented || event.button || event.ctrlKey || event.metaKey ||
          event.shiftKey || event.altKey || !enabled()) return;
      const link = event.target.closest('a[href]');
      if (!link || link.hasAttribute('download') || (link.target && link.target !== '_self') ||
          link.getAttribute('href').startsWith('#')) return;
      follow(event, new URL(link.href));
    });
    doc.addEventListener('submit', event => {
      if (event.defaultPrevented || !enabled()) return;
      const form = event.target;
      if (form.target) return;
      if (form.method !== 'get') {
        if (frame && !canBrowse(new URL(form.action))) form.target = '_top';
        return;
      }
      const url = new URL(form.action);
      url.search = new URLSearchParams(new FormData(form, event.submitter));
      follow(event, url);
    });
  }

  function browse(url, mode = 'pushState') {
    if (!frame && (!watch || mode === 'pushState')) watch = {url:location.href, state:history.state, title:document.title};
    $('#drawer').close();
    $('#dialog').close();
    closeMenu();
    setMini(true);
    document.body.classList.add('browsing');
    history[mode]({mini:true}, '', url);
    const page = el('iframe');
    page.title = 'Browse MyTube';
    page.id = 'mini-browser';
    // Plain HTTP on a LAN may omit Fetch Metadata headers.
    if (!window.isSecureContext) url.searchParams.set('_mini', '1');
    page.src = url;
    page.onload = () => {
      if (frame !== page) return;
      const doc = page.contentDocument;
      if (!doc?.querySelector('#sidebar') || doc.body.dataset.user !== document.body.dataset.user) {
        location.replace(url);
        return;
      }
      function sync() {
        if (frame !== page) return;
        const current = new URL(doc.URL);
        current.searchParams.delete('_mini');
        if (canBrowse(current)) history.replaceState({mini:true}, '', current);
      }
      sync();
      doc.defaultView.navigation?.addEventListener('currententrychange', sync);
      document.title = doc.title;
      listen(doc);
      doc.addEventListener('keydown', event => {
        if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey || event.altKey ||
            event.target.isContentEditable || event.target.matches('input,textarea,select') ||
            doc.querySelector('dialog[open], #popup:not([hidden])')) return;
        if (event.key === 'i') expand();
        else if (event.key === 'k') $('#play').click();
        else if (event.key === 'm') $('#mute').click();
        else return;
        event.preventDefault();
      });
    };
    frame?.remove();
    frame = page;
    document.body.append(page);
  }

  listen(document);
  window.addEventListener('popstate', event => {
    const url = new URL(location.href);
    if (event.state?.mini && canBrowse(url)) browse(url, 'replaceState');
    else if (frame) expand(false);
  });
  $('#close-mini').onclick = () => {
    video.pause();
    if (frame) location.replace(location.href);
    else expand();
  };

  // An explicit Next or autoplay opens a new player. Carry the page over
  // once, and only for the expected video in this account and tab.
  window.addEventListener('load', () => {
    let saved;
    try {
      saved = JSON.parse(sessionStorage.getItem(resumeKey));
      sessionStorage.removeItem(resumeKey);
    } catch { return; }
    if (saved?.id !== info.id || !info.local) return;
    const url = new URL(saved.page, location.origin);
    if (canBrowse(url)) browse(url, 'replaceState');
  }, {once:true});
  return {
    toggle() {
      if (active()) expand();
      else setMini(true);
    },
    next(id) {
      if (frame) {
        try { sessionStorage.setItem(resumeKey, JSON.stringify({id, page:location.href})); }
        catch { /* Next still works without storage. */ }
      }
    },
    changeWatchUrl(url) {
      if (frame) watch.url = url;
      else history.replaceState(history.state, '', url);
    }
  };
}
