(() => {
  const dialog = document.querySelector('[data-editor-terms]');
  if (!dialog) return;

  const userId = dialog.dataset.userId || 'member';
  const sessionKey = `surf-editor-terms-session:${userId}`;
  const deviceKey = `surf-editor-terms-until:${userId}`;
  const form = dialog.querySelector('[data-editor-terms-form]');
  const understood = form.elements.understood;
  function read(area, key) {
    try { return window[area].getItem(key); }
    catch (_) { return null; }
  }
  function write(area, key, value) {
    try { window[area].setItem(key, value); }
    catch (_) { /* Storage is optional; acceptance still unlocks this page. */ }
  }

  const until = Number(read('localStorage', deviceKey));
  if (until > Date.now() || read('sessionStorage', sessionKey) === '1') return;

  dialog.addEventListener('cancel', event => event.preventDefault());
  form.addEventListener('submit', event => {
    if (!understood.checked) {
      event.preventDefault();
      understood.reportValidity();
      return;
    }
    write('sessionStorage', sessionKey, '1');
    if (form.elements.suppress.checked) {
      write('localStorage', deviceKey, String(Date.now() + 30 * 24 * 60 * 60 * 1000));
    }
    // Native method="dialog" closes after a valid submit, including touch and
    // keyboard activation. No checkbox-change event or storage API is required.
    if (form.method !== 'dialog') {
      event.preventDefault();
      dialog.close('accepted');
    }
  });
  dialog.showModal();
})();
