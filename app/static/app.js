const projectSelect = document.querySelector('#project');
projectSelect?.addEventListener('change', () => {
  document.querySelector('#version').value =
    projectSelect.selectedOptions[0].dataset.version;
});

const files = document.querySelector('#files');
files?.addEventListener('change', () => {
  document.querySelector('#filenames').textContent = Array.from(
    files.files,
    (file) => file.name,
  ).join(' · ');
});

function setupBugFilters() {
  const query = document.querySelector('#query');
  const priority = document.querySelector('#priority-filter');
  if (!query || !priority) return;

  const status = document.querySelector('#status-filter');
  const assignee = document.querySelector('#assignee-filter');
  const rows = Array.from(document.querySelectorAll('[data-search]'));
  let page = 0;
  function show() {
    const term = query.value.trim().toLocaleLowerCase('ru');
    const matches = rows.filter(row => row.dataset.search.toLocaleLowerCase('ru').includes(term)
      && (!priority.value || row.dataset.priority === priority.value)
      && (!status.value || row.dataset.status === status.value)
      && (!assignee.value || row.dataset.assignee === assignee.value));
    const pages = Math.ceil(matches.length / 10);
    const visible = new Set(matches.slice(page * 10, page * 10 + 10));
    rows.forEach(row => row.hidden = !visible.has(row));
    document.querySelector('#no-matches').hidden = matches.length > 0 || !rows.length;
    document.querySelector('#bug-pages').hidden = pages <= 1;
    document.querySelector('#page-number').textContent = (page + 1) + ' / ' + pages;
    document.querySelector('#prev-page').disabled = page === 0;
    document.querySelector('#next-page').disabled = page + 1 >= pages;
  }
  for (const control of [query, priority, status, assignee]) {
    control.addEventListener('input', () => { page = 0; show(); });
  }
  document.querySelector('#closed-bugs').addEventListener('click', () => {
    query.value = '';
    priority.value = '';
    assignee.value = '';
    status.value = 'Закрыт';
    page = 0;
    show();
  });
  document.querySelector('#prev-page').addEventListener('click', () => { page--; show(); });
  document.querySelector('#next-page').addEventListener('click', () => { page++; show(); });
  show();
}

function setupMemberPicker() {
  const picker = document.querySelector('#member-picker');
  if (!picker) return;

  const search = picker.querySelector('#member-search');
  const options = Array.from(picker.querySelectorAll('[data-account]'));
  const count = picker.querySelector('#member-count');
  function updateCount() {
    count.textContent =
      ' · ' + picker.querySelectorAll('input[type=checkbox]:checked').length;
  }
  picker.addEventListener('change', (event) => {
    if (event.target.type !== 'checkbox') return;
    const role = event.target.closest('[data-account]').querySelector('select');
    role.disabled = !event.target.checked;
    role.hidden = !event.target.checked;
    updateCount();
  });
  search.addEventListener('input', () => {
    const term = search.value.trim().toLocaleLowerCase('ru');
    for (const option of options) {
      option.hidden = !option.dataset.account
        .toLocaleLowerCase('ru')
        .includes(term);
    }
    picker.querySelector('#no-accounts').hidden = options.some(
      (option) => !option.hidden,
    );
  });
  picker.addEventListener('toggle', () => {
    if (picker.open) search.focus();
  });
  updateCount();
}

setupBugFilters();
setupMemberPicker();

const decision = document.querySelector('#decision');
if (decision) {
  function showDecision() {
    for (const form of document.querySelectorAll('[data-bug-action]')) {
      form.hidden = form.dataset.bugAction !== decision.value;
    }
  }
  decision.addEventListener('change', showDecision);
  showDecision();
}
document.querySelector('#candidate-search')?.addEventListener('input', event => {
  const select = document.querySelector('#candidate');
  select.value = '';
  for (const option of select.options) {
    option.hidden = !!option.value && !option.text.toLocaleLowerCase('ru').includes(event.target.value.trim().toLocaleLowerCase('ru'));
  }
});

for (const input of document.querySelectorAll('input[type="file"]')) {
  input.addEventListener('change', () => {
    const invalid = input.files.length > 5 || Array.from(input.files).some(file => file.size > 5 * 1024 ** 2);
    input.setCustomValidity(invalid ? 'Можно приложить до пяти файлов размером до 5 МиБ каждый.' : '');
    if (invalid) input.reportValidity();
  });
}
