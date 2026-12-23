(() => {
  'use strict';
  const search = document.getElementById('admin-user-search');
  const members = Array.from(document.querySelectorAll('[data-member-email]'));
  search?.addEventListener('input', () => {
    const query = search.value.trim().toLocaleLowerCase();
    let visible = 0;
    for (const member of members) {
      member.hidden = !member.dataset.memberEmail.includes(query);
      if (!member.hidden) visible++;
    }
    document.getElementById('admin-user-results').textContent = `${visible} ${visible === 1 ? 'account' : 'accounts'} shown`;
    document.getElementById('admin-user-empty').hidden = visible !== 0;
  });
  document.addEventListener('submit', event => {
    const form = event.target;
    if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) {
      event.preventDefault();
      return;
    }
    if (form.dataset.busyMessage) {
      const button = event.submitter || form.querySelector('button[type="submit"]');
      if (button) { button.disabled = true; button.textContent = form.dataset.busyMessage; }
    }
  });
})();
