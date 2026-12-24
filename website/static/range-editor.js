import { el, button, clock } from './ui.js';
import { parseTime, validRange } from './segments.js';

export function timestamp(time) {
  const ms = Math.floor(time * 1000 + 1e-6);
  return clock(ms / 1000) + (ms % 1000 ? '.' + String(ms % 1000).padStart(3, '0') : '');
}

export function rangeEditor(video, initial) {
  const fields = el('div','range-editor');
  const error = el('p');
  error.setAttribute('role','alert');

  function field(label, time) {
    const input = el('input');
    input.type = 'text';
    input.value = timestamp(time);
    input.maxLength = 16;
    input.required = true;
    input.onfocus = () => input.select();
    const here = button('Set ' + label.toLowerCase() + ' to current time', () => {
      input.value = timestamp(video.currentTime);
      error.textContent = '';
    }, 'pill', 'Use current');
    here.type = 'button';
    fields.append(el('div','',el('label','',label,input),here));
    return input;
  }

  const start = field('Start', initial.start);
  const end = field('End', initial.end);
  fields.append(error);
  function read() {
    const a = parseTime(start.value), b = parseTime(end.value);
    if (!validRange(a, b, video.duration)) {
      error.textContent = 'Enter times within the video, at least 0.1 seconds apart. Try 0:15 to 0:20.';
      return;
    }
    error.textContent = '';
    return {start:a, end:b};
  }
  return {fields, read};
}
