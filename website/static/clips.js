import { api, submitWithApi } from './client.js';
import { $, info, toast } from './ui.js';
import { rangeEditor, timestamp } from './range-editor.js';
import { share } from './browse.js';
import { addAvailability } from './availability.js';

for (const row of document.querySelectorAll('#clips article')) {
  const open = row.querySelector('[data-share]');
  if (open) {
    addAvailability({local:true}, row.querySelector('.thumb'), row.querySelector('a'));
    open.onclick = () => share({url:open.dataset.share});
    const times = row.querySelector('.clip-times');
    times.textContent = timestamp(times.dataset.start / 1000) + ' – ' + timestamp(times.dataset.end / 1000);
  }
  submitWithApi(row.querySelector('form'), () => {
    if (confirm('Delete this clip? Its shared link will stop working.')) {
      return {path:'/clips/' + encodeURIComponent(row.dataset.id), method:'DELETE'};
    }
  });
}

export function setupClipEditor(video, segment) {
  const panel = $('#clip-editor');
  const form = panel.querySelector('form');
  const name = form.elements.name;
  const preview = form.querySelector('[type=button]');
  const error = form.querySelector('[role=alert]');
  const closeButton = panel.querySelector('.circle');
  let editor, original, previewRange;

  function close() {
    panel.hidden = true;
    if (previewRange && segment.range === previewRange) {
      if (original) segment.set(original.start, original.end);
      else segment.clear();
    }
    previewRange = null;
    $('#clip').focus({preventScroll:true});
  }
  closeButton.onclick = close;
  panel.onkeydown = event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      close();
    }
  };
  $('#clip').onclick = () => {
    if (!panel.hidden) return close();
    if (!Number.isFinite(video.duration)) return toast('Wait for the video to load.');
    const start = Math.max(0, Math.min(video.currentTime, video.duration - 1));
    original = segment.range;
    editor?.fields.remove();
    editor = rangeEditor(video, original || {start, end:Math.min(video.duration, start + 30)});
    form.querySelector('label').after(editor.fields);
    name.value = error.textContent = '';
    panel.hidden = false;
    panel.scrollIntoView({block:'nearest'});
    name.focus({preventScroll:true});
  };
  preview.onclick = () => {
    const range = editor.read();
    if (!range || !segment.set(range.start, range.end)) return;
    previewRange = segment.range;
    video.play().catch(() => toast('Press play to preview your clip.'));
  };
  form.onsubmit = async event => {
    event.preventDefault();
    if (!name.value.trim()) {
      error.textContent = 'Enter a clip name.';
      return name.focus();
    }
    const range = editor.read();
    if (!range || form.ariaBusy === 'true') return;
    const json = {name:name.value.trim(), video_id:info.id,
      start_ms:Math.round(range.start * 1000), end_ms:Math.round(range.end * 1000)};
    const submitted = editor;
    form.ariaBusy = 'true';
    form.querySelector('.white').disabled = true;
    try {
      const response = await api('/clips', {method:'POST', json});
      if (!response.ok) throw new Error();
      const clip = await response.json();
      if (submitted !== editor || panel.hidden) return toast('Saved to Your clips');
      close();
      share(clip);
    } catch {
      if (submitted === editor) error.textContent = 'Couldn’t save this clip. Check the times and your library access.';
    } finally {
      form.ariaBusy = 'false';
      form.querySelector('.white').disabled = false;
    }
  };
}
