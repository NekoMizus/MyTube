import assert from 'node:assert/strict';
import test from 'node:test';
import { setupSearchTabs } from '../website/static/search-tabs.js';

function search(sources, initial) {
  const panels = {};
  const calls = [];
  const ownerDocument = {getElementById:id => panels[id]};
  const tabs = sources.map(source => {
    panels[source] = {};
    return {
      ownerDocument, dataset:{source}, textContent:source, getAttribute:() => source,
      focus() { this.focused = true; }
    };
  });
  setupSearchTabs(tabs, source => {
    calls.push(source);
    const panel = panels[source];
    panel.finish = results => { panel.results = results; };
  }, initial);
  return {tabs, panels, calls};
}

test('Only selected sources load, including during rapid switches and late responses', () => {
  const {tabs:[youtube, nico], panels, calls} = search(['youtube', 'nico']);
  assert.deepEqual(calls, ['youtube']);
  nico.onclick();
  youtube.onclick();
  nico.onclick();
  panels.nico.finish([]);
  panels.youtube.finish(['first']);
  assert.equal(panels.youtube.hidden, true);
  assert.equal(panels.nico.hidden, false);
  youtube.onclick();
  assert.equal(panels.youtube.hidden, false);
  assert.deepEqual(panels.youtube.results, ['first']);
  nico.onclick();
  assert.deepEqual(panels.nico.results, []);
  assert.deepEqual(calls, ['youtube', 'nico']);
});

test('All tabbed starts locally and supports arrow keys and Home without reloading tabs', () => {
  const {tabs:[local, youtube, nico], panels, calls} = search(['local', 'youtube', 'nico']);
  assert.deepEqual(calls, []);
  assert.equal(panels.local.hidden, false);
  local.onkeydown({key:'ArrowLeft', preventDefault() {}});
  assert.equal(nico.focused, true);
  assert.equal(nico.ariaSelected, 'true');
  assert.equal(nico.tabIndex, 0);
  assert.equal(youtube.tabIndex, -1);
  nico.onkeydown({key:'Home', preventDefault() {}});
  assert.equal(local.ariaSelected, 'true');
  local.onkeydown({key:'ArrowRight', preventDefault() {}});
  assert.equal(youtube.ariaSelected, 'true');
  nico.onclick();
  assert.deepEqual(calls, ['nico', 'youtube']);
});

test('A new query starts fresh on the requested source and ignores unknown tabs', () => {
  const sources = ['local', 'youtube', 'nico'];
  const first = search(sources, 'nico');
  first.panels.nico.finish(['first']);
  const next = search(sources, 'nico');
  assert.deepEqual(next.calls, ['nico']);
  assert.equal(next.panels.nico.results, undefined);
  assert.deepEqual(search(sources, 'unknown').calls, []);
});
