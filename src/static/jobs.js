import { api } from './client.js';

// Tell other tabs to recheck their cards without sharing any video or job details.
export const watchQueue = typeof BroadcastChannel === 'undefined' ? null :
  new BroadcastChannel('mytube:downloads:' + document.body.dataset.user);

// A 202 starts a job. Polling returns 200 even while the job is active or if it failed.
export async function downloadJob(task, {waiting, signal} = {}) {
  let response = await api('/downloads', {method:'POST', json:task, signal});
  let job = await response.json();
  if (response.status === 202 && task.kind === 'video') watchQueue?.postMessage('queued');
  while (response.ok && (response.status === 202 || ['queued', 'running'].includes(job.state))) {
    if (!Number.isSafeInteger(job.id)) throw new Error('Missing job ID');
    if (waiting) await waiting(job);
    const seconds = Number(response.headers.get('Retry-After')) || 2;
    await new Promise(resolve => setTimeout(resolve, seconds * 1000));
    signal?.throwIfAborted();
    response = await api('/jobs/' + job.id, {signal});
    job = await response.json();
  }
  return {
    ok:response.ok && job.state !== 'failed', status:job.status ?? response.status,
    error:job.error?.message, result:job.result
  };
}
