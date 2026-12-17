// Refresh protected content after browser-history restoration or a device handoff.
(() => {
  function signedOut() {
    document.body.hidden = true;
    location.replace('/team');
  }
  window.addEventListener('pageshow', event => {
    if (event.persisted) {
      document.body.hidden = true;
      location.reload();
    }
  });
  window.addEventListener('storage', event => {
    if (event.key === 'surf-member-signout') signedOut();
  });
  document.addEventListener('visibilitychange', async () => {
    if (document.visibilityState !== 'visible') return;
    try {
      const response = await fetch('/api/member-session', {cache: 'no-store'});
      if (response.status === 401) signedOut();
    } catch (_) { /* The next request still checks the member session. */ }
  });
})();
