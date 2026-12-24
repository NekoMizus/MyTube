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
export function submitWithApi(form, operation, success = saved) {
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
      if (response.status === 401 && path === '/auth/login') {
        message.textContent = 'Incorrect username or password.';
      } else if (response.status === 429) {
        message.textContent = 'Too many attempts. Try again in a minute.';
      } else {
        message.textContent = data.error.message;
      }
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

function saved(data, {next, message, top}) {
  if (typeof next === 'function') next = next(data);
  if (typeof message === 'function') message = message(data);
  if (message) {
    try {
      const page = new URL(next || location.href, location.href).pathname;
      sessionStorage.setItem('mytube:notice', JSON.stringify({page, message}));
    } catch { /* Navigation still works with browser storage disabled. */ }
  }
  if (next) (top ? window.top : window).location.assign(next);
  else location.reload();
}

export function showNotice() {
  let notice;
  try {
    notice = JSON.parse(sessionStorage.getItem('mytube:notice'));
    sessionStorage.removeItem('mytube:notice');
  } catch { return; }
  if (notice?.page !== location.pathname) return;
  const status = document.createElement('p');
  status.setAttribute('role', 'status');
  status.className = 'notice';
  status.textContent = notice.message;
  document.querySelector('.settings .title-row, .auth h1')?.after(status);
}
