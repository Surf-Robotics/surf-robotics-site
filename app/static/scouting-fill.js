(() => {
  const kiosk = document.querySelector('#scout-kiosk');
  const start = document.querySelector('#scout-start');
  const active = document.querySelector('#scout-active');
  const form = document.querySelector('#scout-fill-form');
  const confirmation = document.querySelector('#scout-confirmation');
  const submitButton = document.querySelector('#scout-submit');
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  let began = false;
  let ending = false;
  let submitting = false;
  try { localStorage.setItem('surf-member-signout', String(Date.now())); } catch (_) { /* Storage is optional. */ }
  if (!kiosk || !start || !active || !form || !confirmation || !submitButton || !document.querySelector('#scout-enter') || !document.querySelector('#scout-next')) return;

  async function end() {
    if (ending) return;
    ending = true;
    active.hidden = true;
    const data = new FormData();
    data.set('csrf_token', csrf);
    // Dispatch revocation before navigation; keepalive also covers tab closure.
    const revoke = fetch('/scouting/handoff/end', {method: 'POST', body: data, keepalive: true});
    try { await revoke; } catch (_) { /* The browser remains logged out even while offline. */ }
    location.replace('/team');
  }

  document.querySelector('#scout-enter').addEventListener('click', async () => {
    const error = document.querySelector('#scout-start-error');
    if (!kiosk.requestFullscreen) {
      error.textContent = 'This browser does not support the Fullscreen API. Open scouting in a browser with fullscreen support.';
      return;
    }
    try {
      await kiosk.requestFullscreen();
      began = true;
      start.hidden = true;
      active.hidden = false;
      form.querySelector('input:not([type="hidden"])')?.focus();
    } catch (_) {
      error.textContent = 'Fullscreen was blocked. Allow fullscreen in your browser and try again. The member account is already signed out.';
    }
  });
  document.addEventListener('fullscreenchange', () => {
    if (began && !document.fullscreenElement) end();
  });
  window.addEventListener('pageshow', event => { if (event.persisted) location.replace('/team'); });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (submitting || ending || !document.fullscreenElement) return;
    submitting = true;
    submitButton.disabled = true;
    const error = document.querySelector('#scout-submit-error');
    error.textContent = '';
    try {
      const response = await fetch(form.action, {method: 'POST', body: new FormData(form)});
      let result;
      try { result = await response.json(); } catch (_) { throw new Error('Your scouting session expired or the server could not save the form. Ask a SURF member to restart the handoff.'); }
      if (!response.ok) throw new Error(result.error || 'Could not save. Please try again.');
      form.reset();
      form.elements.submission.value = result.submission;
      form.hidden = true;
      confirmation.hidden = false;
      confirmation.focus();
      kiosk.scrollTop = 0;
    } catch (problem) {
      error.textContent = problem.message || 'Could not save. Check your connection and try again.';
      error.focus();
    } finally {
      submitting = false;
      submitButton.disabled = false;
    }
  });
  document.querySelector('#scout-next').addEventListener('click', () => {
    confirmation.hidden = true;
    form.hidden = false;
    form.querySelector('input:not([type="hidden"])')?.focus();
    kiosk.scrollTop = 0;
  });
})();
