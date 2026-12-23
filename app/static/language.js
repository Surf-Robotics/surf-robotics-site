(() => {
  const controls = document.querySelector('.language-switch');
  if (!controls) return;
  const status = controls.querySelector('[role="status"]') || document.createElement('span');
  const key = 'surf-language';
  let language = 'en';
  let dictionary;
  let pending;
  const normalize = text => text.trim().replace(/\s+/g, ' ').replace(/[‘’]/g, "'").replace(/[“”]/g, '"');
  const months = 'January February March April May June July August September October November December'.split(' ');
  const weekdays = {Monday:'一', Tuesday:'二', Wednesday:'三', Thursday:'四', Friday:'五', Saturday:'六', Sunday:'日'};
  const original = new WeakMap();
  const skip = 'script,style,pre,code,[translate="no"],[contenteditable],option:not([value]),.comment-body,.blog-comment p,.blog-comment-meta strong';
  const attributes = ['placeholder', 'aria-label', 'title', 'alt'];

  function lookup(text) {
    if (dictionary.has(text)) return dictionary.get(text);
    if (/^ZIP · [\d.]+ MB · Confirmation before download$/.test(text)) {
      return text.replace('Confirmation before download', '下载前需确认');
    }
    const event = text.match(/^(.+) on (.+)$/);
    if (event && dictionary.has(event[1])) return dictionary.get(event[1]) + '，' + (lookup(event[2]) || event[2]);
    const isoDate = text.match(/^(\d{4})-(\d{2})-(\d{2})$/);
    if (isoDate) return isoDate[1] + '年' + Number(isoDate[2]) + '月' + Number(isoDate[3]) + '日';
    const option = text.match(/^(\d{4}-\d{2}-\d{2}) — (.+)$/);
    if (option) return lookup(option[1]) + ' — ' + (lookup(option[2]) || option[2]);
    const day = text.match(/^(\d{4}-\d{2}-\d{2}): (\d+) workshops?$/);
    if (day) return lookup(day[1]) + '：' + day[2] + ' 场工作坊';
    const selected = text.match(/^Selected (.+) on (\d{4}-\d{2}-\d{2})\.$/);
    if (selected) return '已选择 ' + lookup(selected[2]) + '的' + (lookup(selected[1]) || selected[1]) + '。';
    const multiple = text.match(/^Choose one of the (\d+) workshops on (\d{4}-\d{2}-\d{2})\.$/);
    if (multiple) return '请选择 ' + lookup(multiple[2]) + '的 ' + multiple[1] + ' 场工作坊之一。';
    const count = text.match(/^(\d+) (posts? found|comments?)$/);
    if (count) return count[2].startsWith('post') ? '找到 ' + count[1] + ' 篇博文' : count[1] + ' 条评论';
    const date = text.match(/^(?:(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), )?([A-Za-z]+) (?:(\d{1,2}), )?(\d{4})( \(Planned\))?$/);
    if (date) {
      const month = months.findIndex(name => name === date[2] || name.slice(0, 3) === date[2]);
      if (month < 0) return;
      const day = date[3] ? Number(date[3]) + '日' : '';
      const weekday = date[1] ? '星期' + weekdays[date[1]] : '';
      return date[4] + '年' + (month + 1) + '月' + day + weekday + (date[5] ? '（计划中）' : '');
    }
    const numeric = text.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
    if (numeric) return numeric[3] + '年' + Number(numeric[1]) + '月' + Number(numeric[2]) + '日';
  }

  function translate(node) {
    const element = node.ownerElement || node.parentElement;
    if (!element || element.closest(skip) || (node.nodeType === Node.TEXT_NODE && element.closest('textarea'))) return;
    const value = node.nodeValue;
    const saved = original.get(node);
    if (language === 'en') {
      if (saved && saved.translated === value) node.nodeValue = saved.source;
      original.delete(node);
      return;
    }
    if (saved?.translated === value) return;
    const translated = lookup(normalize(value));
    if (!translated) return;
    const output = value.replace(/\S[\s\S]*\S|\S/, () => translated);
    if (output === value) return;
    original.set(node, {source:value, translated:output});
    node.nodeValue = output;
  }

  function walk(root) {
    if (root.nodeType === Node.TEXT_NODE) return translate(root);
    if (root.nodeType !== Node.ELEMENT_NODE) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    do {
      const node = walker.currentNode;
      if (node.nodeType === Node.TEXT_NODE) translate(node);
      else for (const name of attributes) {
        const attr = node.getAttributeNode(name);
        if (attr) translate(attr);
      }
    } while (walker.nextNode());
  }

  // Preserve input values, event handlers and the original English spacing.
  const observer = new MutationObserver(records => {
    for (const record of records) {
      if (record.type === 'characterData') translate(record.target);
      else if (record.type === 'attributes') {
        const attr = record.target.getAttributeNode(record.attributeName);
        if (attr) translate(attr);
      } else record.addedNodes.forEach(walk);
    }
  });
  const publicPage = document.body.classList.contains('public-site') || document.body.classList.contains('translation-page');
  function render() {
    observer.disconnect();
    document.documentElement.lang = language;
    controls.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b.lang === language)));
    const roots = publicPage ? [document.body, document.querySelector('title')] : document.querySelectorAll('.nav,.footer,.skip-link');
    for (const root of roots) {
      if (!root) continue;
      walk(root);
      if (language !== 'en') observer.observe(root, {subtree:true, childList:true, characterData:true, attributeFilter:attributes});
    }
    try { localStorage.setItem(key, language); } catch {}
  }
  async function select(lang) {
    language = lang;
    controls.removeAttribute('title');
    if (lang === 'zh-CN' && !dictionary) {
      try {
        controls.setAttribute('aria-busy', 'true');
        pending ??= fetch('/static/zh-CN.json', {cache:'no-cache'}).then(response => {
          if (!response.ok) throw new Error();
          return response.json();
        });
        const entries = await pending;
        if (language !== lang) return;
        dictionary = new Map(Object.entries(entries).map(([text, value]) => [normalize(text), value]));
      } catch {
        pending = null;
        if (language !== lang) return;
        controls.title = '中文暂时无法加载，请重试。';
        status.textContent = controls.title;
        language = 'en';
        return;
      } finally {
        controls.removeAttribute('aria-busy');
      }
    }
    status.textContent = '';
    render();
  }
  controls.querySelectorAll('button').forEach(button => button.addEventListener('click', () => select(button.lang)));
  try { if (localStorage.getItem(key) === 'zh-CN') select('zh-CN'); } catch {}
})();
