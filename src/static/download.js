import { downloadJob } from './jobs.js';
import { $, data, info } from './ui.js';
import { showMetadata, repairThumbnail } from './watch.js';

const panel = $('#download');
const status = panel.querySelector('[role=status]');
const action = panel.querySelector('button');
const progress = panel.querySelector('progress, .download-icon');
const message = status.textContent;

async function refresh() {
  const url = info.url + (data.has_info ? '&player=1' : '');
  const response = await fetch(url, {mode:'same-origin', redirect:'error', headers:{Accept:'application/json'}});
  if (!response.ok) throw new Error();
  const updated = await response.json();
  if (String(updated.user) !== document.body.dataset.user || updated.video.id !== info.id) throw new Error();
  const wasLocal = info.local;
  if (!data.has_info && updated.has_info) showMetadata(updated);
  if (!wasLocal && updated.video.local) {
    data.sources = updated.sources;
    info.local = true;
    $('#video').src = data.sources[0].url;
    $('#controls').hidden = false;
    $('#clip').hidden = false;
  }
  // Seek previews can finish after playback has already started.
  info.previews = updated.video.previews;
  if (info.local && data.has_info && panel.isConnected) {
    panel.remove();
    if (updated.needs_thumbnail) repairThumbnail();
  }
}

async function download() {
  action.hidden = true;
  progress.hidden = false;
  status.textContent = message;
  action.onclick = download;
  try {
    const response = await downloadJob(panel.dataset.url, null, async job => {
      if ((job.has_info && !data.has_info) || (job.local && !info.local)) await refresh();
    });
    if (response.status === 401 || response.status === 403) {
      status.textContent = 'Reload to check your sign-in and download permissions.';
      action.textContent = 'Reload';
      action.onclick = () => location.reload();
    } else if (response.status === 429) {
      status.textContent = (await response.json()).error;
    } else {
      // A short transfer can finish or fail before the first status check.
      await refresh();
      if (!panel.isConnected) return;
      status.textContent = info.local ? 'Couldn’t download video details.' :
        'Couldn’t download this video. Check the video ID and your connection.';
    }
  } catch {
    status.textContent = 'Couldn’t check the download. Check your connection and try again.';
  }
  progress.hidden = true;
  action.hidden = false;
}

download();
