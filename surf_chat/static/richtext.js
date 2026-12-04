/* Editor and renderer share a small HTML vocabulary, sanitized on the server. */
window.SurfRichText = (() => {
  let selection = null;
  let activeEditor = null;
  const escape = value => String(value).replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  function remember(editor) {
    const current = window.getSelection();
    activeEditor = editor;
    if (current.rangeCount && editor.contains(current.anchorNode)) selection = current.getRangeAt(0).cloneRange();
  }
  function focus(editor) {
    editor.focus();
    const current = window.getSelection();
    if (selection && editor.contains(selection.commonAncestorContainer)) {
      current.removeAllRanges(); current.addRange(selection);
    }
  }
  function command(editor, action, value = null) {
    focus(editor);
    document.execCommand(action, false, value);
    remember(editor);
    editor.dispatchEvent(new Event('input', {bubbles:true}));
  }
  function html(editor) {
    const clone = editor.cloneNode(true);
    for (const font of clone.querySelectorAll('font[color]')) {
      const span = document.createElement('span'); span.style.color = font.getAttribute('color');
      span.append(...font.childNodes); font.replaceWith(span);
    }
    for (const span of clone.querySelectorAll('span[style]')) {
      const color = span.style.color; span.removeAttribute('style');
      if (color) span.style.color = color;
    }
    return clone.innerHTML;
  }
  function plain(editor) { return editor.innerText.replace(/\u00a0/g, ' ').trim(); }
  function init(editor) {
    editor.addEventListener('keyup', () => remember(editor));
    editor.addEventListener('mouseup', () => remember(editor));
    editor.addEventListener('focus', () => remember(editor));
    editor.addEventListener('paste', event => {
      event.preventDefault();
      command(editor, 'insertText', event.clipboardData.getData('text/plain'));
    });
  }
  function link(editor, label, url) {
    let parsed;
    try { parsed = new URL(url); } catch { throw new Error('Enter a valid URL, such as https://example.com.'); }
    if (!['http:','https:','mailto:'].includes(parsed.protocol)) throw new Error('Use an HTTP, HTTPS, or email link.');
    command(editor, 'insertHTML', `<a href="${escape(parsed.href)}">${escape(label || parsed.href)}</a>&nbsp;`);
  }
  function code(editor, language, value) {
    const lang = /^[A-Za-z0-9_+#.-]{1,24}$/.test(language) ? language : 'text';
    command(editor, 'insertHTML', `<pre data-language="${lang}"><code>${escape(value)}</code></pre><p><br></p>`);
  }
  function restore(editor, value) {
    // Browser storage is untrusted. Rebuild the editor from the formatting
    // vocabulary instead of inserting cached HTML directly into the live DOM.
    const template = document.createElement('template'); template.innerHTML = value;
    const allowed = new Set(['p','div','br','strong','b','em','i','u','s','del','a','span','ul','ol','li','blockquote','pre','code']);
    const ignored = new Set(['script','style','iframe','object','embed']);
    function copy(source, target) {
      for (const child of source.childNodes) {
        if (child.nodeType === 3) { target.append(document.createTextNode(child.textContent)); continue; }
        if (child.nodeType !== 1) continue;
        const tag = child.tagName.toLowerCase();
        if (ignored.has(tag)) continue;
        if (!allowed.has(tag)) { copy(child, target); continue; }
        const node = document.createElement(tag);
        if (tag === 'a') {
          try { const url = new URL(child.getAttribute('href')); if (['http:','https:','mailto:'].includes(url.protocol)) node.href = url.href; } catch {}
          if (child.hasAttribute('title')) node.title = child.getAttribute('title');
        }
        if (tag === 'span' && /^(?:#[0-9a-f]{3,8}|rgba?\([\d\s.,%]+\))$/i.test(child.style.color || '')) node.style.color = child.style.color;
        if (['pre','code'].includes(tag) && /^[A-Za-z0-9_+#.-]{1,24}$/.test(child.dataset.language || '')) node.dataset.language = child.dataset.language;
        if (tag === 'ul' && child.dataset.listStyle === 'dash') node.dataset.listStyle = 'dash';
        if (tag === 'ol' && /^\d{1,6}$/.test(child.getAttribute('start') || '')) node.setAttribute('start',child.getAttribute('start'));
        copy(child, node); target.append(node);
      }
    }
    const clean = document.createDocumentFragment(); copy(template.content, clean); editor.replaceChildren(clean);
  }
  function render(message, legacyRenderer) {
    if (!message.rich_body) { const node = legacyRenderer(message.body); node.classList.add('rich-message'); return SurfEmojis.decorate(node); }
    const node = document.createElement('div'); node.className = 'rich-message';
    // Only server-sanitized stored HTML is accepted here; editor HTML is never rendered as a message.
    node.innerHTML = message.rich_body;
    for (const anchor of node.querySelectorAll('a[href]')) { anchor.target = '_blank'; anchor.rel = 'noopener noreferrer'; }
    for (const pre of node.querySelectorAll('pre')) {
      const label = document.createElement('div'); label.className = 'code-label';
      const language = pre.dataset.language || pre.querySelector('code')?.dataset.language || 'text';
      const title = document.createElement('span'); title.textContent = `</> ${language}`;
      const copy = document.createElement('button'); copy.type = 'button'; copy.textContent = 'Copy';
      copy.addEventListener('click', async () => {
        try { await navigator.clipboard.writeText(pre.textContent); copy.textContent = 'Copied'; }
        catch { copy.textContent = 'Select code to copy'; }
      });
      label.append(title, copy); pre.before(label);
    }
    return SurfEmojis.decorate(node);
  }
  return {init, remember, focus, command, html, plain, link, code, restore, render,
          get activeEditor() { return activeEditor; }};
})();
