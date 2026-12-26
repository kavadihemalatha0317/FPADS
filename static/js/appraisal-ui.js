(() => {
  'use strict';
  const dirty = new Set();
  document.querySelectorAll('form[data-confirm-submit]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      if (!window.confirm(form.dataset.confirmSubmit)) event.preventDefault();
    });
  });
  document.querySelectorAll('form[data-track-changes]').forEach((form) => {
    if (form.hasAttribute('data-has-unsaved')) dirty.add(form);
    const changed = (event) => {
      if (event.target.matches('input[type="hidden"], button')) return;
      const reviewed = form.querySelector('[name="reviewed"]');
      if (reviewed && event.target !== reviewed) reviewed.checked = false;
      dirty.add(form);
    };
    form.addEventListener('input', changed);
    form.addEventListener('change', changed);
    form.addEventListener('submit', (event) => {
      if ([...dirty].some((other) => other !== form) && !window.confirm('Other changes on this page have not been saved. Continue?')) {
        event.preventDefault();
        return;
      }
      dirty.clear();
    });
  });
  window.addEventListener('beforeunload', (event) => {
    if (dirty.size) {
      event.preventDefault();
      event.returnValue = '';
    }
  });
  document.querySelectorAll('.entry-table').forEach((table) => {
    const headings = [...table.querySelectorAll('thead th')].map((th) => th.textContent.trim());
    if (!headings.length) return;
    table.querySelectorAll('tbody tr').forEach((row, index) => {
      [...row.cells].forEach((cell, column) => {
        const label = headings[column] || '';
        cell.dataset.label = label;
        cell.querySelectorAll('input, select, textarea').forEach((field) => {
          if (!field.labels?.length) field.setAttribute('aria-label', `${label}, entry ${index + 1}`);
        });
      });
    });
    table.classList.add('enhanced-table');
  });
})();
