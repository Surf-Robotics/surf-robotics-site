(() => {
  document.title = 'Surf Chat';
  const heading = document.querySelector('#auth-screen .page-hero-title');
  if (heading) heading.textContent = 'Surf Chat';
  // Keep chat and attachments in the app; open other links in a separate window.
  const base = document.querySelector('meta[name="chat-base-path"]').content;
  document.addEventListener('click', event => {
    const link = event.target.closest('a[href]');
    if (!link || link.hasAttribute('download')) return;
    const url = new URL(link.href, location.href);
    if (url.origin === location.origin && (url.pathname === base + '/' || url.pathname === base + '/login' || url.pathname.startsWith(base + '/api/attachments/'))) return;
    if (['https:', 'http:', 'mailto:'].includes(url.protocol)) {
      link.target = '_blank'; link.rel = 'noopener noreferrer';
    }
  }, true);
})();
