import { submitWithApi } from './client.js';

for (const form of document.querySelectorAll('form[data-report]')) {
  submitWithApi(form, fields => ({
    path:'/admin/duplicates/' + form.dataset.report, method:'POST', json:Object.fromEntries(fields)
  }));
}

const signup = document.querySelector('#signup-policy');
if (signup) submitWithApi(signup, fields => ({
  path:'/admin/signups', method:'PUT', message:'Signup settings saved.',
  json:{signup:fields.get('signup'), default_category:Number(fields.get('category'))}
}));

function setupRevoke(form) {
  submitWithApi(form, () => ({
    path:'/admin/invites/' + form.dataset.invite, method:'DELETE', message:'Invite revoked.'
  }));
}
for (const form of document.querySelectorAll('form[data-invite]')) setupRevoke(form);

const invite = document.querySelector('#create-invite');
if (invite) {
  submitWithApi(invite, () => ({path:'/admin/invites', method:'POST'}), ({id, code, expires}) => {
    const secret = document.querySelector('#invites .new-code');
    const row = document.querySelector('#invite-row').content.cloneNode(true);
    row.querySelector('strong').textContent = 'Invite #' + id;
    row.querySelector('p').textContent = 'Expires ' + expires + ' UTC';
    const form = row.querySelector('form');
    form.dataset.invite = id;
    setupRevoke(form);
    secret.after(row);
    secret.querySelector('label span').textContent = 'Code for invite #' + id;
    secret.querySelector('[role=status]').textContent = 'Save this code now. You won’t see it again.';
    const field = secret.querySelector('input');
    field.value = code;
    secret.hidden = false;
    field.focus();
  });
}

for (const form of document.querySelectorAll('form[data-request]')) {
  submitWithApi(form, fields => ({
    path:'/admin/requests/' + form.dataset.request, method:'POST', json:Object.fromEntries(fields),
    message:fields.get('decision') === 'approve' ? 'Account created.' : 'Request rejected.'
  }));
}

const member = document.querySelector('form[data-member]');
if (member) submitWithApi(member, fields => {
  const {category, ...values} = Object.fromEntries(fields);
  const category_id = Number(category);
  const next = '/settings/users';
  const id = member.dataset.member;
  if (id) return {
    path:'/admin/users/' + id, method:'PATCH', json:{category_id, overrides:values},
    next, message:'User permissions saved.'
  };
  return {path:'/admin/users', method:'POST', json:{category_id, ...values}, next, message:'Account created.'};
});

const category = document.querySelector('form[data-category]');
if (category) submitWithApi(category, fields => {
  const permissions = {};
  for (const input of category.querySelectorAll('input[type=checkbox]')) {
    permissions[input.name] = fields.has(input.name);
  }
  const id = category.dataset.category;
  return {
    path:'/admin/categories' + (id ? '/' + id : ''), method:id ? 'PUT' : 'POST',
    json:{name:fields.get('name'), permissions}, next:'/settings/categories', message:'Category saved.'
  };
});

const remove = document.querySelector('form[data-delete-category]');
if (remove) submitWithApi(remove, () => ({
  path:'/admin/categories/' + remove.dataset.deleteCategory, method:'DELETE',
  next:'/settings/categories', message:'Category deleted.'
}));

const css = document.querySelector('#css-policy');
if (css) submitWithApi(css, fields => {
  const enabled = fields.get('enabled') === '1';
  return {
    path:'/admin/custom-css', method:'PUT', json:{enabled},
    message:enabled ? 'Custom CSS enabled.' : 'Custom CSS disabled for everyone.'
  };
});

for (const form of document.querySelectorAll('form[data-storage]')) {
  submitWithApi(form, fields => {
    const {action, id, ...values} = Object.fromEntries(fields);
    const path = '/admin/storage';
    const message = 'Storage settings saved.';
    if (action === 'add') return {method:'POST', path, message, json:values};
    if (action === 'remove') return {method:'DELETE', path:path + '/' + id, message};
    return {method:'PUT', path:path + '/rules', message, json:{...values, id:Number(id)}};
  });
}

for (const form of document.querySelectorAll('form.limit-form')) {
  submitWithApi(form, fields => {
    const json = {};
    for (const [key, value] of fields) json[key] = value === '' ? null : Number(value);
    return {method:'PUT', path:'/admin/limits', message:'Download limits saved.', json};
  });
}

const source = document.querySelector('#source-policy');
if (source) submitWithApi(source, fields => ({
  method:'PUT', path:'/admin/sources', message:'Preferred metadata provider saved.', json:Object.fromEntries(fields)
}));

const metadata = document.querySelector('#import-metadata');
if (metadata) submitWithApi(metadata, fields => {
  const dataset = fields.get('dataset');
  return {
    method:'POST', path:'/admin/youniverse',
    json:{dataset, limit:Number(fields.get('limit')), entire:fields.has('entire')},
    message:data => 'YouNiverse ' + dataset + ' import queued as job #' + data.id + '.'
  };
});

const downloader = document.querySelector('#downloader');
if (downloader) submitWithApi(downloader, fields => {
  const config = fields.get('config');
  fields.delete('config');
  const json = {};
  for (const [key, value] of fields) json[key] = value || null;
  return {method:'PATCH', path:'/admin/downloader/' + config, message:'Downloader settings saved.', json};
});
