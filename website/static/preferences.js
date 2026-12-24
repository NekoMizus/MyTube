import { submitWithApi } from './client.js';

function personal(fields, key) {
  const rule = {};
  if (fields.has(key)) rule.value = Number(fields.get(key));
  if (fields.has(key + '_mode')) rule.mode = fields.get(key + '_mode');
  if (fields.has('mode_' + key)) {
    rule.mode = fields.get('mode_' + key);
    rule.revision = fields.get('previous_' + key);
  }
  return rule;
}

function managed(fields, key) {
  const rule = {policy:fields.get('enabled_' + key)};
  if (fields.has('min_' + key)) {
    rule.minimum = Number(fields.get('min_' + key));
    rule.maximum = Number(fields.get('max_' + key));
  }
  return rule;
}

export function setupRanking(form) {
  if (!form) return;
  const scope = form.dataset.scope;
  const query = scope ? '?scope=' + encodeURIComponent(scope) : '';
  submitWithApi(form, fields => {
    const rules = {};
    for (const row of form.querySelectorAll('[data-rule]')) {
      const key = row.dataset.rule;
      const rule = scope ? managed(fields, key) : personal(fields, key);
      if (Object.keys(rule).length) rules[key] = rule;
    }
    const json = {rules};
    if (fields.has('preview_settings')) {
      json.display = {
        availability:fields.get('availability'), score_detail:fields.get('score_detail'),
        hover_previews:fields.has('hover_previews'), resume_previews:fields.has('resume_previews'),
        advanced:fields.has('advanced'), preview_delay_ms:Math.round(Number(fields.get('preview_delay')) * 1000)
      };
    }
    if (!Object.keys(rules).length && !json.display) return location.reload();
    return {method:'PATCH', path:scope ? '/admin/recommendations' + query : '/me/recommendations', json};
  });
  const clear = document.querySelector('#clear-data');
  if (clear) submitWithApi(clear, fields => ({method:'DELETE', path:'/telemetry/' + fields.get('rule')}));
  for (const entry of document.querySelectorAll('#exclusions form')) {
    submitWithApi(entry, fields => {
      const path = '/exclusions/' + fields.get('id');
      if (fields.get('action') === 'remove') return {path:path + query, method:'DELETE'};
      if (fields.get('action') === 'visibility') return {path:path + '/visibility' + query, method:'POST'};
      const json = {kind:fields.get('kind'), target:fields.get('target')};
      if (scope) json.visible = fields.has('visible');
      return {path:'/exclusions' + query, method:'POST', json};
    });
  }
}
