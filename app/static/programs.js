// Keep the original CMS content, including all team forms, when scripts are disabled.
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
  if (path !== '/outreach') return;
  const main = document.querySelector('main');
  if (!main) return;
  const headings = [...main.querySelectorAll('section h2')];
  const section = label => headings.find(h => h.textContent.trim() === label)?.closest('section');
  const workshops = section('Free STEM Workshops');
  const resources = section('Learning Resources');
  const signup = section('Get Notified');
  if (!workshops || !resources || !signup) return;
  const nav = document.createElement('nav');
  nav.className = 'program-links container';
  nav.id = 'surf-directory';
  nav.setAttribute('aria-label', 'On this page');
  const parts = (el, prefix) => [...el.querySelectorAll('strong')].find(s => s.textContent.startsWith(prefix));
  const impact = parts(resources, 'Community impact');
  const targets = [
    ['events', 'Upcoming Events', parts(workshops, 'Upcoming events')],
    ['workshops', 'Free STEM Workshops', workshops],
    ['resources', 'Learning Resources', resources],
    ['impact', 'Community Impact', impact],
    ['past', 'Past Outreach Events', impact?.closest('p')?.nextElementSibling],
    ['partners', 'Partner With Us', parts(workshops, 'Partner with us')],
    ['notify', 'Get Notified', signup]
  ];
  for (const [id, title, target] of targets) {
    if (!target) continue;
    target.id ||= id;
    target.classList.add('surf-anchor');
    nav.append(link(title, '#' + target.id));
  }
  main.prepend(nav, workshops, resources, signup);
  const hero = document.querySelector('.page-hero-title');
  if (hero?.textContent.trim() === 'Outreach & Sponsors') {
    hero.textContent = 'Outreach';
    document.title = 'Outreach | Surf Robotics';
  }
  const copy = workshops.querySelector('.cms-copy');
  const actions = document.createElement('div');
  actions.className = 'outreach-actions';
  const registration = link('Get registration updates', '#notify');
  registration.className = 'btn btn-primary';
  const support = link('Support a workshop', '/sponsors');
  support.className = 'btn btn-primary';
  actions.append(registration, support);
  copy?.append(actions);
  resources.querySelector('.cms-copy')?.append(link('Watch robot demonstrations', '/live-media#demos'));
  const media = section('Live & Media');
  // Keep the editor's media summary available as a fallback for existing links.
  if (media) media.querySelector('.cms-copy')?.append(link('Watch videos and explore tutorials', '/live-media'));
  for (const a of main.querySelectorAll('a[href^="mailto:"]')) {
    const topic = new URL(a.href).searchParams.get('subject');
    if (topic === 'STEM workshop updates') a.dataset.notify = 'workshops';
    if (topic === 'Livestream updates') a.dataset.notify = 'live';
    if (topic === 'Workshop and livestream updates') a.dataset.notify = 'both';
  }
  if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
})();
