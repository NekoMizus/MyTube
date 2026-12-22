// Submit once. Poll the read-only status URL, including when the source request is slow.
export async function downloadJob(url, body, token = document.body.dataset.csrf, waiting) {
  let response = await fetch(url, {
    method: 'POST', mode: 'same-origin', body,
    headers: {'X-CSRF-Token': token, 'X-MyTube': 'watch', Prefer: 'respond-async'}
  });
  while (response.status === 202) {
    const location = response.headers.get('Location');
    if (!location) throw new Error('Missing job location');
    waiting?.();
    await new Promise(resolve => setTimeout(resolve, (Number(response.headers.get('Retry-After')) || 2) * 1000));
    response = await fetch(location, {mode: 'same-origin', redirect: 'error'});
  }
  return response;
}
