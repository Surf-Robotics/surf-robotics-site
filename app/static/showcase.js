(() => {
  const countdown = document.querySelector('[data-countdown]');
  if (countdown) {
    const zone = 'America/Los_Angeles';
    const pacific = new Intl.DateTimeFormat('sv-SE', {timeZone:zone, year:'numeric', month:'2-digit', day:'2-digit'});
    const {day, clock} = countdown.dataset;
    function tick() {
      const zh = document.documentElement.lang === 'zh-CN';
      const days = (Date.parse(day) - Date.parse(pacific.format(new Date()))) / 86400000;
      const seconds = Math.ceil((Date.parse(countdown.dataset.countdown) - Date.now()) / 1000);
      let text;
      if (days < 0) text = zh ? '活动已结束' : 'Event ended';
      else if (clock && seconds > 0) {
        const hms = [Math.floor(seconds / 3600) % 24, Math.floor(seconds / 60) % 60, seconds % 60];
        const d = Math.floor(seconds / 86400);
        text = (d ? d + (zh ? ' 天 ' : 'd ') : '') + hms.map(n => String(n).padStart(2,'0')).join(':');
      } else if (days === 0) text = zh ? '活动当天' : 'Event day';
      else text = zh ? '还有 ' + days + ' 天' : days + (days === 1 ? ' day to go' : ' days to go');
      if (countdown.textContent !== text) countdown.textContent = text;
    }
    tick();
    setInterval(tick, clock ? 1000 : 30000);
    new MutationObserver(tick).observe(document.documentElement, {attributes:true, attributeFilter:['lang']});
  }

  if ('IntersectionObserver' in window && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        const el = entry.target;
        observer.unobserve(el);
        const match = el.textContent.match(/^(\d+)(\+?)$/);
        if (!match || !Number(match[1])) continue;
        el.setAttribute('aria-label', el.textContent);
        const start = performance.now();
        function frame(now) {
          const t = Math.max(0, Math.min(1,(now-start)/850));
          el.textContent = Math.round(Number(match[1]) * (1 - (1-t)**3)) + match[2];
          if (t < 1) requestAnimationFrame(frame);
        }
        requestAnimationFrame(frame);
      }
    });
    document.querySelectorAll('.stat-num').forEach(n => observer.observe(n));
  }

  const rail = document.querySelector('.version-rail');
  if (rail) {
    const versions = [...document.querySelectorAll('.robot-version')];
    const links = [...rail.querySelectorAll('a')];
    const all = document.querySelector('#show-versions');
    all.hidden = false;
    function choose(hash) {
      const selected = links.find(a => a.hash === hash);
      for (const a of links) a.setAttribute('aria-current', String(a === selected));
      for (const section of versions) {
        section.hidden = !!selected && '#' + section.id !== hash;
        if (section.hidden) section.querySelectorAll('video').forEach(video => video.pause());
      }
      all.setAttribute('aria-pressed', String(!selected));
    }
    function select(hash) {
      if (location.hash !== hash) history.pushState(null, '', hash);
      choose(hash);
      document.querySelector('#evolution').scrollIntoView();
    }
    rail.addEventListener('click', e => {
      const anchor = e.target.closest('a');
      if (!anchor || e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault();
      select(anchor.hash);
    });
    all.onclick = () => select('#evolution');
    window.addEventListener('hashchange', () => choose(location.hash));
    choose(location.hash);
  }

  const dialog = document.querySelector('.photo-dialog');
  if (!dialog?.showModal) return;
  const filters = document.querySelector('#gallery-filters');
  const photos = [...document.querySelectorAll('#gallery a[data-category]')];
  const slide = dialog.querySelector('img');
  const play = dialog.querySelector('[data-action="play"]');
  let visible = photos, index = 0, timer;
  filters.hidden = false;
  filters.addEventListener('click', e => {
    const button = e.target.closest('button');
    if (!button) return;
    for (const b of filters.children) b.setAttribute('aria-pressed', String(button === b));
    for (const photo of photos) photo.hidden = !!button.dataset.category && photo.dataset.category !== button.dataset.category;
    visible = photos.filter(photo => !photo.hidden);
  });
  function show(next) {
    index = (next + visible.length) % visible.length;
    const photo = visible[index];
    slide.src = photo.href;
    slide.alt = photo.dataset.category;
    dialog.querySelector('#photo-title').textContent = (index + 1) + ' / ' + visible.length + '   ·   ' + slide.alt;
    dialog.querySelector('#photo-caption').textContent = photo.dataset.caption;
    dialog.querySelectorAll('button:not([data-action=close])').forEach(b => b.hidden = visible.length < 2);
  }
  function stop() {
    clearInterval(timer);
    timer = null;
    play.textContent = 'Slideshow';
  }
  photos.forEach(photo => photo.onclick = e => {
    if (e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    show(visible.indexOf(photo));
    dialog.showModal();
  });
  dialog.addEventListener('close',stop);
  dialog.addEventListener('keydown', e => {
    if (e.key === 'ArrowRight') show(index+1);
    if (e.key === 'ArrowLeft') show(index-1);
  });
  dialog.onclick = e => {
    switch (e.target.dataset.action) {
      case 'next': show(index+1); break;
      case 'prev': show(index-1); break;
      case 'close': dialog.close(); break;
      case 'play':
        if (timer) stop();
        else {
          timer = setInterval(() => show(index+1), 4000);
          play.textContent = 'Pause';
        }
    }
  };
})();
