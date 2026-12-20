// Shared navigation. The script loads after the page markup.
(() => {
  const button = document.getElementById('navToggle');
  const links = document.getElementById('navLinks');
  if (!button || !links) return;

  button.setAttribute('aria-controls', links.id);
  links.querySelector('a.active')?.setAttribute('aria-current', 'page');
  function setOpen(open) {
    button.setAttribute('aria-expanded', String(open));
    links.classList.toggle('active', open);
    button.classList.toggle('active', open);
  }
  setOpen(false);
  button.addEventListener('click', () => setOpen(!links.classList.contains('active')));
  document.addEventListener('click', event => {
    if (!button.contains(event.target)) setOpen(false);
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && links.classList.contains('active')) {
      setOpen(false);
      button.focus();
    }
  });
  links.closest('nav').addEventListener('focusout', event => {
    if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false);
  });
  matchMedia('(max-width: 1250px)').addEventListener('change', () => setOpen(false));
})();
