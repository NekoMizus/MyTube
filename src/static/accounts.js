for (const toggle of document.querySelectorAll('.password button')) {
  const input = toggle.previousElementSibling;
  toggle.hidden = false;
  toggle.onclick = () => {
    const visible = input.type === 'password';
    input.type = visible ? 'text' : 'password';
    toggle.setAttribute('aria-pressed', String(visible));
  };
}

const copy = document.querySelector('#copy-code');
if (copy) {
  const code = document.querySelector('#invite-code');
  const status = document.querySelector('.new-code [role=status]');
  copy.hidden = false;
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(code.value);
      status.textContent = 'Code copied. Share it only with your invitee.';
    } catch {
      code.select();
      status.textContent = 'Copy the selected code and save it before leaving this page.';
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
