// Only the built-in website opts into cookie authentication. Never expose the session ID to JS.
export function api(path, {method = 'GET', json, signal, keepalive} = {}) {
  const headers = {'X-CSRF-Token': document.body.dataset.csrf};
  if (json !== undefined) headers['Content-Type'] = 'application/json';
  return fetch('/api/v1' + path, {
    method, headers, signal, keepalive, mode:'same-origin', credentials:'same-origin', redirect:'error',
    body:JSON.stringify(json)
  });
}
