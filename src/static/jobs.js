// Tell other tabs to recheck their cards without sharing any video or job details.
export const watchQueue = typeof BroadcastChannel === 'undefined' ? null :
  new BroadcastChannel('mytube:downloads:' + document.body.dataset.user);

// Submit once. Poll the read-only status URL, including when the source request is slow.
export async function downloadJob(url, body, waiting, signal) {
  let response = await fetch(url, {
    method: 'POST', mode: 'same-origin', body, signal,
    headers: {'X-CSRF-Token': document.body.dataset.csrf, 'X-MyTube': 'watch', Prefer: 'respond-async'}
  });
  if (response.status === 202 && url.startsWith('/watch/download/')) watchQueue?.postMessage('queued');
  while (response.status === 202) {
    const location = response.headers.get('Location');
    if (!location) throw new Error('Missing job location');
    if (waiting) await waiting(await response.json());
    await new Promise(resolve => setTimeout(resolve, (Number(response.headers.get('Retry-After')) || 2) * 1000));
    response = await fetch(location, {mode: 'same-origin', redirect: 'error', signal});
  }
  return response;
}
