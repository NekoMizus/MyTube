const find = selector => document.querySelector(selector);
const endpoint = find('#endpoint');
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
  const {operation} = operations[endpoint.selectedIndex];
  find('#summary').textContent = operation.summary;
  find('#note').textContent = operation.description;
  find('#scope').textContent = operation['x-scope'] || 'Public';
  find('#definition').textContent = JSON.stringify(operation, null, 2);
  find('#fields').replaceChildren();
  for (const param of operation.parameters) {
    const choices = param.schema.enum || (param.schema.type === 'boolean' ? ['true', 'false'] : null);
    const input = document.createElement(choices ? 'select' : 'input');
    if (choices) {
      if (!param.required) input.add(new Option('Any', ''));
      for (const value of choices) input.add(new Option(value));
    }
    input.required = !!param.required;
    input.placeholder = param.schema.default ?? '';
    field(param.name, param.name + (param.required ? ' (required)' : ''), input);
  }
  if (operation.requestBody) {
    const input = document.createElement('textarea');
    input.rows = 6;
    input.required = true;
    input.value = JSON.stringify(operation.requestBody.content['application/json'].example, null, 2);
    field('json', 'JSON body', input);
  }
  result.textContent = '';
  output.textContent = 'Waiting for a request';
}

async function init() {
  const response = await fetch(find('#spec').href);
  const spec = await response.json();
  for (const [path, methods] of Object.entries(spec.paths)) {
    for (const [method, operation] of Object.entries(methods)) {
      operations.push({method:method.toUpperCase(), path:spec.servers[0].url + path, operation});
      endpoint.add(new Option(method.toUpperCase() + ' ' + path));
      if (path === '/info') endpoint.selectedIndex = operations.length - 1;
    }
  }
  select();
  endpoint.onchange = select;
  submit.disabled = false;
}

form.onsubmit = async event => {
  event.preventDefault();
  const {method, path, operation} = operations[endpoint.selectedIndex];
  let target = path;
  const headers = new Headers();
  const params = new URLSearchParams();
  const token = find('#token').value.trim();
  const data = new FormData(form);
  try {
    if (token) headers.set('Authorization', 'Bearer ' + token);
    for (const param of operation.parameters) {
      const value = data.get(param.name);
      if (!value) continue;
      if (param.in === 'path') {
        if (value === '.' || value === '..' || value.includes('/')) throw new Error('Invalid path parameter.');
        target = target.replace('{' + param.name + '}', encodeURIComponent(value));
      } else if (param.in === 'header') headers.set(param.name, value);
      else params.set(param.name, value);
    }
    if (params.size) target += '?' + params;
    let body;
    if (operation.requestBody) {
      headers.set('Content-Type', 'application/json');
      body = JSON.stringify(JSON.parse(data.get('json')));
    }
    if (method === 'DELETE' && !confirm('Delete this resource?')) return;
    endpoint.disabled = submit.disabled = true;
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
    endpoint.disabled = submit.disabled = false;
  }
};
init().catch(() => { output.textContent = 'Could not load the specification.'; });
