import assert from 'node:assert/strict';
import test from 'node:test';
import { setupLoadMore } from '../website/static/pagination.js';

test('Automatic loading pauses until the next batch is ready and stops at the end', t => {
  let observer;
  globalThis.IntersectionObserver = class {
    constructor(callback) { observer = this; this.notify = callback; }
    observe(button) { this.target = button; }
    disconnect() { this.target = null; }
    takeRecords() { return []; }
  };
  t.after(() => { delete globalThis.IntersectionObserver; });

  const button = {};
  const loads = [];
  const setNext = setupLoadMore(button, true);
  setNext(manual => loads.push(manual));
  assert.equal(observer.target, button);
  observer.notify([{isIntersecting:false}]);
  assert.deepEqual(loads, []);
  observer.notify([{isIntersecting:true}]);
  assert.deepEqual(loads, [false]);
  assert.equal(observer.target, null);
  button.disabled = true;
  button.onclick();
  assert.deepEqual(loads, [false]);
  button.disabled = false;
  button.onclick();
  assert.deepEqual(loads, [false,true]);

  setNext(() => setNext(null));
  assert.equal(observer.target, button);
  observer.notify([{isIntersecting:true}]);
  assert.equal(observer.target, null);
  assert.equal(button.hidden, true);
});

test('Disabled infinite scroll and browsers without observers keep the manual button', t => {
  globalThis.IntersectionObserver = class { constructor() { assert.fail('Unexpected observer'); } };
  t.after(() => { delete globalThis.IntersectionObserver; });
  for (const automatic of [false, true]) {
    if (automatic) delete globalThis.IntersectionObserver;
    const button = {};
    const setNext = setupLoadMore(button, automatic);
    setNext(manual => {
      assert.equal(manual, true);
      setNext(null);
    });
    assert.equal(button.hidden, false);
    button.onclick();
    assert.equal(button.hidden, true);
  }
});
