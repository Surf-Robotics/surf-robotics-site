(() => {
  const path = location.pathname.replace(/\.html$/, '').replace(/^\/index$/, '/');
  const workshop = document.querySelector('.hero-actions a[href^="/outreach"]');
  if (workshop?.textContent.trim() === 'Free STEM Workshops') workshop.href = '/outreach#workshops';
  function link(text, href) {
    const a = document.createElement('a');
    a.textContent = text;
    a.href = href;
    return a;
  }
  if (path === '/') {
    const teach = [...document.querySelectorAll('.highlights h3')].find(h => h.textContent.trim() === 'Teach');
    if (teach && !teach.parentElement.querySelector('a')) {
      teach.parentElement.append(link('Explore workshops', '/outreach#workshops'));
    }
    const updates = document.querySelector('.blog-teaser-header > div');
    if (updates && !updates.querySelector('a')) updates.append(link('Read the team’s build notes', '/blog'));
    return;
  }
})();
