(() => {
  const controls = document.querySelector('.language-switch');
  if (!controls) return;
  const key = 'surf-language';
  let language = 'en';
  let dictionary;
  const original = new WeakMap();
  const skip = 'script,style,textarea,pre,code,[translate="no"],[contenteditable],option:not([value]),.comment-body';
  const attributes = ['placeholder', 'aria-label', 'title', 'alt'];

  function lookup(text) {
    if (Object.hasOwn(dictionary, text)) return dictionary[text];
    const count = text.match(/^(\d+) (posts? found|comments?)$/);
    if (count) return count[2].startsWith('post') ? '找到 ' + count[1] + ' 篇博文' : count[1] + ' 条评论';
    const date = text.match(/^(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), (\w+) (\d+), (\d{4})$/);
    if (date) {
      const month = 'January February March April May June July August September October November December'.split(' ').indexOf(date[1]);
      if (month >= 0) return date[3] + '年' + (month + 1) + '月' + date[2] + '日';
    }
  }

  function translate(node) {
    const element = node.ownerElement || node.parentElement;
    if (!element || element.closest(skip)) return;
    const value = node.nodeValue;
    const saved = original.get(node);
    if (language === 'en') {
      if (saved && saved.translated === value) node.nodeValue = saved.source;
      original.delete(node);
      return;
    }
    const translated = lookup(value.trim().replace(/\s+/g, ' '));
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
      else record.addedNodes.forEach(walk);
    }
  });
  const publicPage = /^\/(?:index|about|season|robot|resources|outreach|live-media|sponsors|blog|team)?(?:\.html)?\/?$/.test(location.pathname)
    || /^\/(?:outreach\/(?:join|reach-out|request-address)|live-media\/register)\/?$/.test(location.pathname);
  function render() {
    observer.disconnect();
    document.documentElement.lang = language;
    controls.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b.lang === language)));
    const roots = publicPage ? [document.body, document.querySelector('title')] : document.querySelectorAll('.nav,.footer');
    for (const root of roots) {
      walk(root);
      if (language !== 'en') observer.observe(root, {subtree:true, childList:true, characterData:true});
    }
    try { localStorage.setItem(key, language); } catch {}
  }
  async function select(lang) {
    language = lang;
    if (lang === 'zh-CN' && !dictionary) {
      try {
        const response = await fetch('/static/zh-CN.json');
        if (!response.ok) throw new Error();
        dictionary = await response.json();
      } catch {
        language = 'en';
        controls.title = '中文暂时无法加载，请重试。';
      }
    }
    render();
  }
  controls.querySelectorAll('button').forEach(button => button.addEventListener('click', () => select(button.lang)));
  try { if (localStorage.getItem(key) === 'zh-CN') select('zh-CN'); } catch {}
})();
