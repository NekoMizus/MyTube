import { setupRanking } from './preferences.js';
import { api, showNotice, submitWithApi } from './client.js';
import { browserData } from './storage.js';

showNotice();

const layout = document.querySelector('#search-layout');
if (layout) submitWithApi(layout, fields => ({
  path:'/me/search', method:'PUT', json:{layout:fields.get('layout')}, message:'Search settings saved.'
}));

const accountExport = document.querySelector('#account-export');
if (accountExport) {
  const button = accountExport.querySelector('button');
  const status = accountExport.querySelector('[role=status]');
  accountExport.querySelector('[data-browser]').hidden = false;
  accountExport.onsubmit = async event => {
    event.preventDefault();
    if (button.disabled) return;
    button.disabled = true;
    status.textContent = 'Preparing your file…';
    try {
      const response = await api('/me/export');
      if (!response.ok) throw new Error();
      const data = await response.json();
      const userId = document.body.dataset.user;
      if (String(data.account.id) !== userId) throw new Error();
      try {
        data.browser = browserData(localStorage, userId);
      } catch {
        data.browser = null;
      }
      const link = document.createElement('a');
      link.download = 'mytube-account.json';
      link.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type:'application/json'}));
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 60000);
      status.textContent = data.browser ? '' : 'Browser storage was unavailable. Only server data is included.';
    } catch {
      status.textContent = 'Couldn’t download your data. Refresh the page and try again.';
    } finally {
      button.disabled = false;
    }
  };
}

for (const toggle of document.querySelectorAll('.password button')) {
  const input = toggle.previousElementSibling;
  toggle.hidden = false;
  toggle.onclick = () => {
    const visible = input.type === 'password';
    input.type = visible ? 'text' : 'password';
    toggle.setAttribute('aria-pressed', String(visible));
  };
}

const deletion = document.querySelector('#delete-account');
if (deletion) {
  const {days, timing} = deletion.elements;
  const action = deletion.querySelector('button[type=submit] span');
  function updateTiming() {
    const immediate = timing.value === 'now';
    days.disabled = immediate;
    days.required = !immediate;
    action.textContent = immediate ? 'Delete account now' : 'Schedule deletion';
  }
  deletion.addEventListener('change', updateTiming);
  updateTiming();
}

const copy = document.querySelector('#copy-code');
if (copy) {
  const code = document.getElementById(copy.dataset.target || 'invite-code');
  const status = document.querySelector('.new-code [role=status]');
  copy.hidden = false;
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(code.value);
      status.textContent = copy.dataset.target ? 'Token copied.' : 'Code copied. Share it only with your invitee.';
    } catch {
      code.select();
      status.textContent = 'Copy the selection before leaving this page.';
    }
  };
}

const category = document.querySelector('select[name=category]');
if (category) {
  function showInheritance() {
    const defaults = category.selectedOptions[0].dataset;
    for (const select of document.querySelectorAll('.override select')) {
      select.options[0].textContent = defaults[select.name] === '1' ? 'Inherit (Allow)' : 'Inherit (Deny)';
    }
  }
  category.onchange = showInheritance;
  showInheritance();
}

const appearance = document.querySelector('#appearance');
if (appearance) {
  submitWithApi(appearance, fields => ({
    path:'/me/appearance', method:'PUT', json:{css:fields.get('css')},
    message:fields.get('css').trim() ? 'Custom CSS saved.' : 'Default appearance restored.'
  }));
  const editor = appearance.elements.css;
  const preview = document.querySelector('#style-preview');
  const frame = preview.querySelector('iframe').contentDocument;
  const example = appearance.querySelector('[data-example]');
  const clear = appearance.querySelector('[data-clear]');
  const status = appearance.querySelector('[role=status]');
  const style = frame.createElement('style');
  frame.body.append(preview.querySelector('template').content.cloneNode(true), style);
  preview.hidden = false;

  function updatePreview() {
    style.textContent = editor.value;
    example.hidden = !!editor.value;
    clear.hidden = !editor.value;
    status.textContent = editor.value === editor.defaultValue ? '' : 'Unsaved changes';
  }
  function fill(value) {
    editor.value = value;
    updatePreview();
    editor.focus();
  }
  editor.oninput = updatePreview;
  example.onclick = () => fill(editor.placeholder);
  clear.onclick = () => fill('');
  updatePreview();
}

setupRanking(document.querySelector('#ranking'));

const advanced = document.querySelector('#ranking [name=advanced]');
if (advanced) {
  const weights = document.querySelectorAll('[data-weight]');
  advanced.onchange = () => {
    for (const input of weights) {
      input.type = advanced.checked ? 'number' : 'range';
      input.nextElementSibling.value = input.value;
    }
  };
  for (const input of weights) {
    input.oninput = () => input.nextElementSibling.value = input.value;
  }
}

for (const select of document.querySelectorAll('.consent select')) {
  const points = select.closest('.rule').querySelector('[data-weight]');
  if (!points) continue;
  function validate() {
    const zero = points.valueAsNumber === 0 && select.value === 'use';
    select.setCustomValidity(zero ? 'Choose a nonzero weight, record only, or stop and choose what to keep.' : '');
  }
  points.addEventListener('input', validate);
  select.onchange = validate;
  validate();
}

const downloader = document.querySelector('#downloader');
if (downloader) {
  const picker = document.querySelector('#config-picker');
  const config = picker.querySelector('select');
  const add = downloader.querySelector('.add-option select');
  const defaults = downloader.querySelector('[data-defaults]');
  const extras = downloader.querySelectorAll('[data-extra]');
  const status = downloader.querySelector('[role=status]');
  const snapshot = () => new URLSearchParams(new FormData(downloader)).toString();
  const initial = snapshot();

  function showChanges() {
    status.textContent = snapshot() === initial ? '' : 'Unsaved changes';
  }
  downloader.addEventListener('input', showChanges);
  picker.querySelector('button').hidden = true;
  config.onchange = () => {
    if (snapshot() !== initial && !confirm('Discard unsaved changes and switch configurations?')) {
      config.value = downloader.elements.config.value;
      return;
    }
    picker.requestSubmit();
  };

  function showOption(row, visible) {
    row.hidden = !visible;
    const choice = add.querySelector(`option[value="${row.dataset.extra}"]`);
    choice.hidden = visible;
    add.parentElement.hidden = !add.querySelector('option:not([hidden]):not([value=""])');
  }

  for (const row of extras) {
    const field = downloader.elements[row.dataset.extra];
    const remove = row.querySelector('button');
    showOption(row, field.value !== '');
    remove.hidden = false;
    remove.onclick = () => {
      field.value = '';
      showOption(row, false);
      showChanges();
      add.focus();
    };
  }
  add.onchange = () => {
    if (!add.value) return;
    const field = downloader.elements[add.value];
    add.value = '';
    showOption(field.closest('[data-extra]'), true);
    field.focus();
  };
  defaults.hidden = false;
  defaults.onclick = () => {
    for (const field of downloader.querySelectorAll('input[type=number], select')) field.value = '';
    for (const row of extras) showOption(row, false);
    showChanges();
  };
}
