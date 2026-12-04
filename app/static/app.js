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

  function filterBugs() {
    const term = query.value.trim().toLocaleLowerCase('ru');
    const rows = document.querySelectorAll('[data-search]');
    let visible = 0;
    for (const row of rows) {
      row.hidden =
        !row.dataset.search.toLocaleLowerCase('ru').includes(term) ||
        Boolean(priority.value && row.dataset.priority !== priority.value);
      if (!row.hidden) visible++;
    }
    document.querySelector('#no-matches').hidden =
      visible > 0 || rows.length === 0;
  }
  query.addEventListener('input', filterBugs);
  priority.addEventListener('change', filterBugs);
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
