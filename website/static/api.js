const find = selector => document.querySelector(selector);
const endpoint = find('#endpoint');
const filter = find('#filter');
const form = find('form');
const submit = find('button');
const output = find('output');
const result = find('pre');
const operations = [];

function field(name, description, input) {
  const label = document.createElement('label');
  input.name = name;
  label.append(description, input);
  find('#fields').append(label);
}

function select() {
  const {operation} = operations[endpoint.value];
  find('#summary').textContent = operation.summary;
  find('#note').textContent = operation.description;
  find('#scope').textContent = operation['x-scope'] || 'Public';
  find('#definition').textContent = JSON.stringify(operation, null, 2);
  find('#fields').replaceChildren();
  for (const param of operation.parameters) {
    const many = param.schema.type === 'array';
    const choices = param.schema.enum || param.schema.items?.enum ||
      (param.schema.type === 'boolean' ? ['true', 'false'] : null);
    const input = document.createElement(choices ? 'select' : 'input');
    if (choices) {
      input.multiple = many;
      if (!many && !param.required) input.add(new Option('Any', ''));
      for (const value of choices) input.add(new Option(value));
    } else if (param.schema.type === 'integer') {
      input.type = 'number';
      if (param.schema.minimum != null) input.min = param.schema.minimum;
      if (param.schema.maximum != null) input.max = param.schema.maximum;
    }
    input.required = !!param.required;
    input.placeholder = param.schema.default ?? '';
    field(param.name, param.name + (param.required ? ' (required)' : ''), input);
  }
  if (operation.requestBody) {
    const input = document.createElement('textarea');
    input.rows = 6;
    input.required = true;
    input.spellcheck = false;
    input.autocomplete = 'off';
    input.value = JSON.stringify(operation.requestBody.content['application/json'].example, null, 2);
    field('json', 'JSON body', input);
  }
  result.textContent = '';
  output.textContent = 'Waiting for a request';
}

function filterEndpoints() {
  const previous = endpoint.value;
  const terms = filter.value.toLowerCase().trim().split(/\s+/);
  const groups = new Map();
  for (const [index, {label, operation}] of operations.entries()) {
    const text = (label + ' ' + operation.summary + ' ' + operation.operationId).toLowerCase();
    if (!terms.every(term => text.includes(term))) continue;
    const name = operation.tags[0];
    if (!groups.has(name)) {
      const group = document.createElement('optgroup');
      group.label = name;
      groups.set(name, group);
    }
    const option = new Option(label, String(index));
    option.selected = previous ? previous === option.value : label === 'GET /info';
    groups.get(name).append(option);
  }
  endpoint.replaceChildren(...groups.values());
  endpoint.disabled = submit.disabled = !groups.size;
  if (groups.size) {
    if (endpoint.selectedIndex < 0) endpoint.selectedIndex = 0;
    select();
  } else {
    for (const id of ['summary', 'scope', 'note', 'fields', 'definition']) find('#' + id).replaceChildren();
    result.textContent = '';
    output.textContent = 'No matching endpoints';
  }
}

async function init() {
  const response = await fetch(find('#spec').href);
  const spec = await response.json();
  for (const [path, methods] of Object.entries(spec.paths)) {
    for (const [method, operation] of Object.entries(methods)) {
      const label = method.toUpperCase() + ' ' + path;
      operations.push({label, method:method.toUpperCase(), path:spec.servers[0].url + path, operation});
    }
  }
  filterEndpoints();
  filter.oninput = filterEndpoints;
  filter.disabled = false;
  endpoint.onchange = select;
}

form.onsubmit = async event => {
  event.preventDefault();
  if (submit.disabled) return;
  const {method, path, operation} = operations[endpoint.value];
  let target = path;
  const headers = new Headers();
  const params = new URLSearchParams();
  const token = find('#token').value.trim();
  const data = new FormData(form);
  try {
    if (token && operation.security.length) headers.set('Authorization', 'Bearer ' + token);
    for (const param of operation.parameters) {
      const value = data.get(param.name);
      if (!value) continue;
      if (param.in === 'path') {
        if (value === '.' || value === '..' || value.includes('/')) throw new Error('Invalid path parameter.');
        target = target.replace('{' + param.name + '}', encodeURIComponent(value));
      } else if (param.in === 'header') headers.set(param.name, value);
      else for (const item of data.getAll(param.name)) params.append(param.name, item);
    }
    if (params.size) target += '?' + params;
    let body;
    if (operation.requestBody) {
      headers.set('Content-Type', 'application/json');
      body = JSON.stringify(JSON.parse(data.get('json')));
    }
    if (method === 'DELETE' && !confirm('Delete this resource?')) return;
    filter.disabled = endpoint.disabled = submit.disabled = true;
    output.textContent = 'Sending…';
    result.textContent = '';
    const response = await fetch(target, {method, headers, body, credentials:'omit', redirect:'error', mode:'same-origin'});
    output.textContent = response.status + ' ' + response.statusText;
    if (method !== 'HEAD' && response.headers.get('Content-Type')?.includes('application/json')) {
      result.textContent = JSON.stringify(await response.json(), null, 2);
    } else {
      await response.body?.cancel();
      result.textContent = [...response.headers].map(([k,v]) => k + ': ' + v).join('\n');
    }
  } catch (error) {
    output.textContent = 'Request failed';
    result.textContent = error.message;
  } finally {
    filter.disabled = endpoint.disabled = submit.disabled = false;
  }
};
init().catch(() => { output.textContent = 'Could not load the specification.'; });
