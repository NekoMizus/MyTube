const latency = document.querySelector('#latency');
const speed = document.querySelector('#speed');
const pause = document.querySelector('#pause');
const download = document.querySelector('#download');
const results = document.querySelector('tbody');
const service = location.port === '5001' ? 'API' : 'Website';
document.querySelector('#service').textContent = service + ' · Port ' + location.port;

const active = new Map();
let interval;
let paused = false;

function record(when, transfer, id, server, elapsed, error) {
  const slow = elapsed >= (transfer ? 3000 : 1000);
  const result = error ? 'failure' : slow ? 'slow' : 'ok';
  const output = transfer ? speed : latency;
  const time = Math.round(elapsed) + ' ms';
  output.textContent = error || (transfer ? (8000 / elapsed).toFixed(1) + ' Mbps' : time);
  output.dataset.result = result;

  const row = results.insertRow(0);
  const identifier = document.createElement('code');
  identifier.textContent = id;
  row.insertCell().append(when, identifier);
  const status = document.createElement('small');
  status.dataset.result = result;
  status.textContent = error || (slow ? 'Slow' : 'OK');
  row.insertCell().append(transfer ? '1 MB' : 'Server info', status);
  row.insertCell().textContent = time;
  row.insertCell().textContent = server ? server + ' ms' : '—';
  if (results.rows.length > 30) results.deleteRow(-1);
}

async function check(transfer = false) {
  if (active.has(transfer) || document.hidden) return;
  const controller = new AbortController();
  active.set(transfer, controller);
  if (transfer) {
    download.disabled = true;
    download.textContent = 'Testing…';
  }
  const timeout = setTimeout(() => controller.abort(), transfer ? 15000 : 4000);
  const id = crypto.getRandomValues(new Uint32Array(1))[0].toString(16).padStart(8, '0');
  const when = new Date().toISOString().slice(11, 19);
  const start = performance.now();
  let server, error;
  try {
    const response = await fetch(transfer ? '/diagnostics/download' : '/api/v1/info', {
      headers: {'X-MyTube-Probe': id}, signal: controller.signal,
      cache: 'no-store', credentials: 'omit', redirect: 'error'
    });
    server = response.headers.get('Server-Timing')?.match(/app;dur=([\d.]+)/)?.[1];
    if (response.status !== 200) {
      error = 'HTTP ' + response.status;
    } else if (transfer) {
      if ((await response.arrayBuffer()).byteLength !== 1000000) error = 'Incomplete';
    } else {
      const info = await response.json();
      if (info.server !== 'MyTube' || info.api_version !== 'v1') error = 'Invalid reply';
    }
    if (!error && response.headers.get('X-MyTube-Request-Id') !== id) error = 'No tracing';
  } catch (e) {
    error = controller.signal.aborted ? 'Timeout' : e instanceof SyntaxError ? 'Invalid reply' : 'Failed';
  } finally {
    clearTimeout(timeout);
  }
  if (active.get(transfer) !== controller) return;
  active.delete(transfer);
  record(when, transfer, id, server, performance.now() - start, error);
  if (transfer) resetDownload();
}

function resetDownload() {
  download.disabled = false;
  download.textContent = 'Run 1 MB test';
}

function schedule() {
  clearInterval(interval);
  // Ignore incomplete checks after a pause or tab suspension.
  for (const [transfer, controller] of active) {
    if (transfer && !document.hidden) continue;
    controller.abort();
    active.delete(transfer);
    if (transfer) resetDownload();
  }
  if (!document.hidden && !paused) {
    check();
    interval = setInterval(check, 5000);
  }
}

pause.onclick = () => {
  paused = !paused;
  pause.textContent = paused ? 'Resume checks' : 'Pause checks';
  schedule();
};
download.onclick = () => check(true);
document.addEventListener('visibilitychange', schedule);
schedule();
