import { downloadJob } from './jobs.js';

const panel = document.querySelector('#download');
const status = panel.querySelector('[role=status]');
const action = panel.querySelector('button');
const progress = panel.querySelector('progress');
const video = document.querySelector('#video');
const message = status.textContent;

async function download() {
  action.hidden = true;
  progress.hidden = false;
  status.textContent = message;
  try {
    const response = await downloadJob(panel.dataset.url, null, panel.dataset.csrf, () => {
      status.textContent = 'Waiting for your download to finish…';
    });
    if (response.status === 401 || response.status === 403) {
      status.textContent = 'Reload to check your sign-in and download permissions.';
      progress.hidden = true;
      action.hidden = false;
      action.textContent = 'Reload';
      action.onclick = () => location.reload();
      return;
    }
    if (response.status === 429) {
      status.textContent = (await response.json()).error;
      progress.hidden = true;
      action.hidden = false;
      action.onclick = download;
      return;
    }
    if (response.status !== 204) throw new Error();
    // Keep the original timestamp and autoplay parameters. Never interrupt playback.
    if (!video || (video.paused && !video.played.length && !video.currentTime)) {
      location.reload();
      return;
    }
    status.textContent = 'Video details are ready.';
    action.textContent = 'Reload to show details';
    action.onclick = () => location.reload();
  } catch {
    status.textContent = video ? 'Couldn’t download video details.' :
      'Couldn’t download this video. Check the video ID and your connection.';
    action.onclick = download;
  }
  progress.hidden = true;
  action.hidden = false;
}

download();
