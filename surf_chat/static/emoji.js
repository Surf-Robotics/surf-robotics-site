/* Team artwork uses portable shortcodes in stored messages, never user-supplied images. */
window.SurfEmojis = (() => {
  let custom = [], regular = [], catalog = new Map(), loading = null;
  let picker, results, search, caption, target = null, category = 'all';
  const recentKey = () => `surf-chat:${basePath}:emoji-recents:${state.me?.id || 'guest'}`;
  function recent() {
    try { const value = JSON.parse(localStorage.getItem(recentKey()) || '[]'); return Array.isArray(value) ? value.filter(code => catalog.has(code)).slice(0,24) : []; }
    catch { return []; }
  }
  function remember(code) {
    try { localStorage.setItem(recentKey(), JSON.stringify([code,...recent().filter(item => item !== code)].slice(0,24))); } catch {}
  }
  function glyph(code) {
    const item = catalog.get(code);
    if (!item?.asset) return document.createTextNode(code);
    const image = document.createElement('img'); image.className = 'surf-custom-emoji';
    image.src = appUrl('/static/' + item.asset); image.alt = code; image.title = item.label;
    image.width = 24; image.height = 24; image.draggable = false;
    return image;
  }
  function decorate(root) {
    function walk(node) {
      for (const child of [...node.childNodes]) {
        if (child.nodeType === 1 && !child.matches('pre, code, a, .code-label')) walk(child);
        else if (child.nodeType === 3 && child.textContent.includes(':surf')) {
          const parts = child.textContent.split(/(:surf(?:_[a-z0-9]+)*:)/g);
          if (parts.some(part => catalog.get(part)?.asset)) child.replaceWith(...parts.map(part => catalog.get(part)?.asset ? glyph(part) : document.createTextNode(part)));
        }
      }
    }
    walk(root); return root;
  }
  function load() {
    if (!loading) loading = fetch(appUrl('/static/emoji-catalog.json')).then(response => {
      if (!response.ok) throw new Error('Could not load emojis.');
      return response.json();
    }).then(data => {
      custom = data.custom.filter(item => /^:surf(?:_[a-z0-9]+)*:$/.test(item.shortcode) && /^(?:emojis\/[a-z0-9-]+\.svg|brand\/surf-logo\.png)$/.test(item.asset));
      regular = data.regular.filter(item => typeof item.emoji === 'string');
      catalog = new Map([...custom.map(item => [item.shortcode,item]),...regular.map(item => [item.emoji,item])]);
      for (const node of document.querySelectorAll('.rich-message, .message-text')) decorate(node);
      for (const button of document.querySelectorAll('.message-actions [data-action="react"]')) {
        if (catalog.get(button.dataset.emoji)?.asset) { button.firstChild.replaceWith(glyph(button.dataset.emoji)); button.setAttribute('aria-label',`React with ${catalog.get(button.dataset.emoji).label}`); }
      }
    }).catch(error => { loading = null; throw error; });
    return loading;
  }
  function close(restoreFocus = false) {
    if (!picker) return;
    const previous = target; target = null; picker.classList.add('hidden');
    previous?.anchor?.setAttribute('aria-expanded','false');
    if (restoreFocus && previous?.anchor?.isConnected) previous.anchor.focus({preventScroll:true});
  }
  function position() {
    if (!target) return;
    const rect = target.anchor.getBoundingClientRect();
    const width = Math.min(368,window.innerWidth-16), height = Math.min(440,window.innerHeight-24);
    picker.style.width = `${width}px`; picker.style.maxHeight = `${height}px`;
    picker.style.left = `${Math.max(8,Math.min(rect.left,window.innerWidth-width-8))}px`;
    const above = rect.top - height - 8;
    picker.style.top = `${Math.max(8,Math.min(above >= 8 ? above : rect.bottom+8,window.innerHeight-height-8))}px`;
  }
  async function choose(code) {
    const destination = target; if (!destination) return;
    close();
    if (destination.editor) {
      if (!state.me || destination.user !== state.me.id || !destination.editor.isConnected) return;
      SurfRichText.command(destination.editor,'insertText',code);
      remember(code);
    } else {
      try {
        const data = await api(`/api/conversations/${destination.cid}/messages/${destination.messageId}/reactions`,{method:'POST',body:{emoji:code}});
        if (state.me?.id === destination.user) { updateMessage(data.message); remember(code); }
      } catch (error) { toast(error.message); }
    }
  }
  function render() {
    results.replaceChildren();
    const query = search.value.trim().toLocaleLowerCase().replace(/^:|:$/g,'');
    const matches = item => `${item.label} ${item.keywords} ${item.shortcode || item.emoji}`.toLocaleLowerCase().includes(query);
    const groups = category === 'recent' ? [['Recently used',recent().map(code => catalog.get(code))]] : [
      ...(category !== 'regular' ? [['Surf Robotics',custom]] : []),
      ...(category !== 'surf' ? [...new Set(regular.map(item => item.group))].map(group => [group,regular.filter(item => item.group === group)]) : [])
    ];
    let count = 0;
    for (const [label,items] of groups) {
      const filtered = items.filter(matches); if (!filtered.length) continue;
      const heading = document.createElement('h3'); heading.textContent = label;
      const grid = document.createElement('div'); grid.className = 'emoji-grid';
      for (const item of filtered) {
        const code = item.shortcode || item.emoji;
        const button = document.createElement('button'); button.type = 'button'; button.className = 'emoji-choice'; button.dataset.emoji = code;
        button.title = `${item.label}${item.shortcode ? ' ' + code : ''}`; button.setAttribute('aria-label',button.title);
        button.append(glyph(code)); button.addEventListener('click',() => choose(code));
        button.addEventListener('focus',() => { caption.textContent = button.title; });
        button.addEventListener('pointerover',() => { caption.textContent = button.title; });
        grid.append(button); count++;
      }
      results.append(heading,grid);
    }
    if (!count) { const empty = document.createElement('p'); empty.className = 'emoji-empty'; empty.textContent = category === 'recent' && !query ? 'Your emoji choices will appear here.' : 'No matching emojis. Try robot, wave, or happy.'; results.append(empty); }
    results.scrollTop = 0;
    caption.textContent = target?.editor ? 'Choose an emoji or type a Surf shortcode.' : 'Choose a reaction for this message.';
    for (const button of picker.querySelectorAll('[data-emoji-category]')) button.setAttribute('aria-pressed',String(button.dataset.emojiCategory === category));
  }
  function init() {
    picker = document.querySelector('#emoji-picker'); if (!picker) return;
    document.body.append(picker); picker.setAttribute('role','dialog'); picker.setAttribute('aria-label','Emojis');
    const header = document.createElement('div'); header.className = 'emoji-header';
    const title = document.createElement('strong'); title.textContent = 'Emojis';
    const dismiss = document.createElement('button'); dismiss.type = 'button'; dismiss.textContent = '\u00d7'; dismiss.setAttribute('aria-label','Close emoji picker'); dismiss.addEventListener('click',() => close(true));
    header.append(title,dismiss);
    search = document.createElement('input'); search.type = 'search'; search.placeholder = 'Search emojis'; search.setAttribute('aria-label','Search emojis'); search.addEventListener('input',render);
    const tabs = document.createElement('div'); tabs.className = 'emoji-categories'; tabs.setAttribute('role','group'); tabs.setAttribute('aria-label','Emoji collections');
    for (const [key,label] of [['all','All'],['surf','Surf'],['regular','Everyday'],['recent','Recent']]) {
      const button = document.createElement('button'); button.type = 'button'; button.dataset.emojiCategory = key; button.textContent = label;
      button.addEventListener('click',() => { category = key; render(); }); tabs.append(button);
    }
    results = document.createElement('div'); results.className = 'emoji-results';
    caption = document.createElement('div'); caption.className = 'emoji-caption';
    picker.append(header,search,tabs,results,caption);
    picker.addEventListener('keydown',event => {
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true); return; }
      const buttons = [...results.querySelectorAll('.emoji-choice')], index = buttons.indexOf(document.activeElement);
      if (event.key === 'ArrowDown' && event.target === search && buttons.length) { event.preventDefault(); buttons[0].focus(); return; }
      if (index >= 0 && ['ArrowRight','ArrowLeft','ArrowDown','ArrowUp','Home','End'].includes(event.key)) {
        event.preventDefault(); const columns = window.innerWidth <= 420 ? 7 : 8;
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length-1 : index + ({ArrowRight:1,ArrowLeft:-1,ArrowDown:columns,ArrowUp:-columns}[event.key]);
        buttons[Math.max(0,Math.min(buttons.length-1,next))].focus();
      }
      if (event.key === 'Tab') {
        const focusable = [...picker.querySelectorAll('button,input')];
        const first = focusable[0], last = focusable.at(-1);
        if (event.shiftKey && event.target === first) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && event.target === last) { event.preventDefault(); first.focus(); }
      }
    });
    document.addEventListener('pointerdown',event => { if (target && !picker.contains(event.target) && !target.anchor.contains(event.target)) close(); });
    window.addEventListener('resize',position);
    load().catch(() => {});
  }
  async function open(anchor, destination) {
    if (target?.anchor === anchor) { close(true); return; }
    close(); if (!state.me) return;
    if (destination.editor) SurfRichText.remember(destination.editor);
    target = {anchor,...destination,user:state.me.id}; const request = target;
    anchor.setAttribute('aria-expanded','true');
    try { await load(); } catch { close(); toast('Emojis could not load. Please try again.'); return; }
    if (target !== request) return;
    search.value = ''; category = 'all'; render(); picker.classList.remove('hidden'); position(); search.focus();
  }
  return {init,close,open,glyph,decorate,label:code => catalog.get(code)?.label || code,get isOpen() { return Boolean(target); }};
})();
