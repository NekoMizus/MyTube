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
    const response = await fetch(panel.dataset.url, {
      method: 'POST', mode: 'same-origin', headers: {'X-MyTube': 'watch', 'X-CSRF-Token': panel.dataset.csrf}
    });
    if (response.status === 401 || response.status === 403) {
      status.textContent = 'Reload to check your sign-in and download permissions.';
      progress.hidden = true;
      action.hidden = false;
      action.textContent = 'Reload';
      action.onclick = () => location.reload();
      return;
    }
    if (response.status === 202) {
      status.textContent = 'Waiting for a download to finish…';
      setTimeout(download, Number(response.headers.get('Retry-After')) * 1000);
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
