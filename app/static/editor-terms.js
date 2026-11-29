(() => {
  const dialog = document.querySelector('[data-editor-terms]');
  if (!dialog) return;

  const userId = dialog.dataset.userId || 'member';
  const sessionKey = `surf-editor-terms-session:${userId}`;
  const deviceKey = `surf-editor-terms-until:${userId}`;
  const form = dialog.querySelector('[data-editor-terms-form]');
  const understood = form.elements.understood;
  const continueButton = form.querySelector('button[type="submit"]');

  try {
    const until = Number(localStorage.getItem(deviceKey));
    if (until > Date.now()) return;
    if (until) localStorage.removeItem(deviceKey);
    if (sessionStorage.getItem(sessionKey) === '1') return;
  } catch (_) {
    // If browser storage is unavailable, require acknowledgement on this page.
  }

  dialog.showModal();
  dialog.addEventListener('cancel', event => event.preventDefault());
  understood.addEventListener('change', () => {
    continueButton.disabled = !understood.checked;
  });
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (!understood.checked) return;
    try {
      sessionStorage.setItem(sessionKey, '1');
      if (form.elements.suppress.checked) {
        localStorage.setItem(deviceKey, String(Date.now() + 30 * 24 * 60 * 60 * 1000));
      }
    } catch (_) {
      // Acknowledgement still unlocks this page when browser storage is unavailable.
    }
    dialog.close();
  });
})();
