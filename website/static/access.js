import { submitWithApi } from './client.js';

const origins = document.querySelector('#save-origins');
if (origins) submitWithApi(origins, fields => ({
  path:'/admin/origins', method:'PUT', message:'Allowed origins saved.',
  json:{origins:fields.get('origins').split('\n').map(line => line.trim()).filter(Boolean)}
}));

function setupRevoke(form) {
  submitWithApi(form, () => ({
    path:'/me/tokens/' + form.dataset.token, method:'DELETE', message:'App access revoked.'
  }));
}
for (const form of document.querySelectorAll('form[data-token]')) setupRevoke(form);

function showToken(data) {
  const section = document.querySelector('#new-token');
  const secret = section.querySelector('input');
  secret.value = data.token;
  section.querySelector('[role=status]').textContent = '';
  section.hidden = false;
  secret.focus();
  const list = document.querySelector('#app-tokens');
  const row = document.querySelector('#token-row').content.cloneNode(true);
  const form = row.querySelector('form');
  form.dataset.token = data.id;
  form.querySelector('strong').textContent = data.name;
  form.querySelector('p').textContent = data.scopes.join(' ');
  const expiry = data.expires ? 'Expires ' + data.expires + ' UTC' : 'No expiration';
  form.querySelector('small').textContent = 'Created ' + data.created + ' UTC · ' + expiry;
  form.querySelector('button').setAttribute('aria-label', 'Revoke ' + data.name);
  setupRevoke(form);
  list.querySelector('h2').after(row);
  list.hidden = false;
  create.reset();
}

const create = document.querySelector('#create-token');
if (create) submitWithApi(create, fields => {
  const json = {name:fields.get('name'), scopes:fields.getAll('scope')};
  if (fields.get('days')) json.days = Number(fields.get('days'));
  return {path:'/me/tokens', method:'POST', json};
}, showToken);
