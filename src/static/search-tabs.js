// Each tab owns its panel for the lifetime of one query. A late response can
// fill that panel without changing which one the viewer has open.
export function setupSearchTabs(tabs, showSource, initial) {
  const opened = new Set(['local']);
  setupTabs(tabs, tabs.find(tab => tab.dataset.source === initial), tab => {
    const source = tab.dataset.source;
    if (opened.has(source)) return;
    opened.add(source);
    showSource(source, tab.textContent);
  });
}

export function setupTabs(tabs, initial, onSelect = () => {}) {
  function select(tab) {
    for (const option of tabs) {
      const active = option === tab;
      option.ariaSelected = String(active);
      option.tabIndex = active ? 0 : -1;
      if (!active) option.ownerDocument.getElementById(option.getAttribute('aria-controls')).hidden = true;
    }
    // Channel tabs reuse the same grid, while search and metadata have separate panels.
    tab.ownerDocument.getElementById(tab.getAttribute('aria-controls')).hidden = false;
    onSelect(tab);
  }

  tabs.forEach((tab, index) => {
    tab.onclick = () => select(tab);
    tab.onkeydown = event => {
      const next = {ArrowRight:index + 1, ArrowLeft:index - 1, Home:0, End:tabs.length - 1}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      const target = tabs[(next + tabs.length) % tabs.length];
      target.focus();
      select(target);
    };
  });
  select(initial || tabs[0]);
}
