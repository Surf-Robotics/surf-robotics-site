(() => {
  const dialog = document.getElementById('reminders');
  const trigger = document.querySelector('.remind-open');
  const form = document.getElementById('reminder-form');
  const language = form?.elements.language;
  function localize() {
    const zh = document.documentElement.lang === 'zh-CN';
    document.querySelectorAll('[data-local-time]').forEach(el => {
      const when = new Date(el.dataset.localTime);
      const label = new Intl.DateTimeFormat(zh ? 'zh-CN' : 'en-US', {
        month:'short', day:'numeric', hour:'numeric', minute:'2-digit', timeZoneName:'short'
      }).format(when);
      el.textContent = (zh ? '您当地时间 ' : 'Your local time · ') + label;
    });
    document.querySelectorAll('.calendar-options a').forEach(a => {
      a.href = zh ? a.dataset.zh : a.dataset.en;
    });
    if (language) language.value = language.dataset.saved || (zh ? 'zh-CN' : 'en');
  }
  localize();
  new MutationObserver(localize).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
  function open() {
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop = 0;
  }
  if (trigger && dialog) trigger.addEventListener('click', e => { e.preventDefault(); open(); });
  const close = document.getElementById('reminder-close');
  if (close && dialog) close.onclick = () => dialog.close();
  if (location.hash === '#reminders' && trigger && dialog) {
    history.replaceState(null, '', '#streams');
    open();
  }
  if (form) {
    const error = document.getElementById('reminder-error');
    form.addEventListener('submit', e => {
      if (!form.querySelector('[name=offset]:checked')) {
        e.preventDefault();
        error.hidden = false;
        form.querySelector('[name=offset]').focus();
      }
    });
    form.addEventListener('change', () => { error.hidden = true; });
  }
})();
