// Only the built-in website opts into cookie authentication. Never expose the session ID to JS.
export function api(path, {method = 'GET', json, signal, keepalive} = {}) {
  const headers = {'X-CSRF-Token': document.body.dataset.csrf};
  if (json !== undefined) headers['Content-Type'] = 'application/json';
  return fetch('/api/v1' + path, {
    method, headers, signal, keepalive, mode:'same-origin', credentials:'same-origin', redirect:'error',
    body:JSON.stringify(json)
  });
}

// Keep the form's action for browsers without JavaScript. Build the JSON before disabling controls.
export function submitWithApi(form, operation, success = () => location.reload()) {
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (form.ariaBusy === 'true') return;
    const fields = new FormData(form, event.submitter);
    fields.delete('csrf');
    const task = operation(fields);
    if (!task) return;
    const {path, method, json} = task;
    const button = event.submitter;
    const message = document.createElement('p');
    message.className = 'notice error';
    message.setAttribute('role', 'alert');
    form.querySelector('[data-api-error]')?.remove();
    form.ariaBusy = 'true';
    if (button) button.disabled = true;
    try {
      const response = await api(path, {method, json});
      const data = response.status === 204 ? null : await response.json();
      if (response.ok) {
        await success(data, task);
        return;
      }
      message.textContent = data.error.message;
    } catch {
      message.textContent = 'Couldn’t confirm the change. Reload to check your connection.';
    } finally {
      form.ariaBusy = 'false';
      if (button) button.disabled = false;
    }
    message.dataset.apiError = '';
    form.append(message);
  });
}
