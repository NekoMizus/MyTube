import assert from 'node:assert/strict';
import test from 'node:test';

globalThis.document = {body:{dataset:{user:'2', csrf:'session proof'}}};
globalThis.BroadcastChannel = undefined;
const {downloadJob} = await import('../website/static/jobs.js');

test('Poll a queued download with the API session header until its terminal state', async t => {
  const requests = [];
  const replies = [
    Response.json({id:17}, {status:202, headers:{'Retry-After':'0.001'}}),
    Response.json({id:17, state:'running', downloaded:true}, {headers:{'Retry-After':'0.001'}}),
    Response.json({id:17, state:'done', result:{video_id:'nv:sm9'}})
  ];
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    requests.push({path, options});
    return replies.shift();
  });
  const updates = [];
  const task = {kind:'video', video_id:'nv:sm9'};
  const response = await downloadJob(task, {waiting:job => updates.push(job)});
  assert.equal(response.result.video_id, task.video_id);
  assert.deepEqual(requests.map(r => r.path), ['/api/v1/downloads', '/api/v1/jobs/17', '/api/v1/jobs/17']);
  assert.equal(requests[0].options.method, 'POST');
  assert.deepEqual(JSON.parse(requests[0].options.body), task);
  assert.equal(updates[1].downloaded, true);
  for (const {options} of requests) {
    assert.equal(options.headers['X-CSRF-Token'], 'session proof');
    assert.equal(options.mode, 'same-origin');
    assert.equal(options.redirect, 'error');
  }
});

test('Cached, denied and failed jobs preserve their distinct results', async t => {
  const replies = [
    Response.json({cached:true, result:{channel_id:'A'}}),
    Response.json({error:{message:'Quota'}}, {status:429}),
    Response.json({id:4}, {status:202, headers:{'Retry-After':'0.001'}}),
    Response.json({id:4, state:'failed', status:502, error:{message:'Failed'}})
  ];
  t.mock.method(globalThis, 'fetch', () => replies.shift());
  const task = {kind:'channel', channel:'@test'};
  assert.equal((await downloadJob(task)).result.channel_id, 'A');
  assert.equal((await downloadJob(task)).error, 'Quota');
  const failure = await downloadJob(task);
  assert.equal(failure.ok, false);
  assert.equal(failure.status, 502);
  assert.equal(failure.error, 'Failed');
});
