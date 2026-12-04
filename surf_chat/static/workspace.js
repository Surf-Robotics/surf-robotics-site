/* Per-member browser drafts and adjustable workspace panes. */
window.SurfWorkspace = (() => {
  const records = new Map(), files = new Map();
  const missingFiles = {main:null, thread:null};
  const prefix = `surf-chat:v1:${basePath}:`;
  let layout = {sidebar:320, thread:null}, layoutOwner = null;
  const read = key => { try { return JSON.parse(localStorage.getItem(key)); } catch { return null; } };
  const write = (key, value) => {
    try { if (value === null) localStorage.removeItem(key); else localStorage.setItem(key,JSON.stringify(value)); return true; }
    catch { return false; }
  };
  function context(target) {
    const cid = target === 'thread' ? state.thread?.cid : state.activeId;
    const root = target === 'thread' ? state.thread?.root.id : 0;
    if (!state.me || !cid || (target === 'thread' && !root)) return null;
    return {key:`${prefix}draft:${state.me.id}:${cid}:${root}`, cid, root, target,
      editor:$(target === 'thread' ? '#thread-input' : '#message-input')};
  }
  function recordFor(key) {
    if (records.has(key)) return records.get(key);
    const stored = read(key);
    if (!stored || typeof stored.html !== 'string' || stored.html.length > 1000000) return null;
    const attachment = stored.attachment && typeof stored.attachment.name === 'string' && Number.isFinite(stored.attachment.size)
      ? {name:stored.attachment.name.slice(0,160), size:Math.max(0,stored.attachment.size)} : null;
    const record = {html:stored.html, attachment, persisted:true}; records.set(key,record); return record;
  }
  function status(target, record, restored = false) {
    const node = $(target === 'thread' ? '#thread-draft-status' : '#message-draft-status');
    const text = !record ? '' : !record.persisted ? 'Draft kept in this tab' : record.attachment ? 'Draft saved · Reattach files after reload' : restored ? 'Draft restored' : 'Draft saved';
    if (node.textContent !== text) node.textContent = text;
  }
  function saveDraft(target) {
    const ctx = context(target); if (!ctx) return null;
    const file = target === 'thread' ? state.threadFile : state.file;
    const attachment = file ? {name:file.name, size:file.size} : missingFiles[target];
    const html = SurfRichText.html(ctx.editor);
    if (!SurfRichText.plain(ctx.editor) && !attachment) {
      records.delete(ctx.key); files.delete(ctx.key); write(ctx.key,null); status(target,null); return {key:ctx.key, record:null};
    }
    let record = recordFor(ctx.key);
    if (!record || record.html !== html || JSON.stringify(record.attachment) !== JSON.stringify(attachment) || (file && files.get(ctx.key) !== file)) {
      record = {html, attachment}; record.persisted = html.length <= 1000000 && write(ctx.key,{html,attachment}); records.set(ctx.key,record);
    }
    else if (!record.persisted && html.length <= 1000000) record.persisted = write(ctx.key,{html,attachment});
    if (file) { files.set(ctx.key,file); missingFiles[target] = null; }
    else if (!attachment) files.delete(ctx.key);
    status(target,record); return {key:ctx.key,record};
  }
  function saveVisibleDrafts() { saveDraft('main'); saveDraft('thread'); }
  function restoreDraft(target) {
    const ctx = context(target); if (!ctx) return;
    const record = recordFor(ctx.key);
    if (target === 'thread') clearThreadFile(); else clearAttachment();
    ctx.editor.replaceChildren();
    if (record) SurfRichText.restore(ctx.editor,record.html);
    if (record?.attachment) {
      const file = files.get(ctx.key);
      if (target === 'thread') state.threadFile = file || null; else state.file = file || null;
      missingFiles[target] = file ? null : record.attachment;
      $(target === 'thread' ? '#thread-file-name' : '#attachment-name').textContent = `${file ? '' : 'Reattach: '}${record.attachment.name} · ${formatSize(record.attachment.size)}`;
      $(target === 'thread' ? '#thread-attachment' : '#attachment-chip').classList.remove('hidden');
      if (file) renderAttachmentWarning(target,file);
      else {
        const warning = $(target === 'thread' ? '#thread-attachment-warning' : '#attachment-warning');
        warning.textContent = `Attach “${record.attachment.name}” again before sending, or remove it from this draft.`;
        warning.classList.remove('hidden');
      }
    }
    status(target,record,true);
    if (target === 'main') {
      const count = SurfRichText.plain(ctx.editor).length;
      $('#message-count').textContent = count > 16000 ? `${count.toLocaleString()} / 20,000` : '';
    }
  }
  function clearSentDraft(snapshot) {
    if (!snapshot) return true;
    // A response for a previous send must not erase a newer draft typed while
    // navigating away and back during the request.
    if ((records.get(snapshot.key) || null) !== snapshot.record) return false;
    records.delete(snapshot.key); files.delete(snapshot.key); write(snapshot.key,null);
    for (const target of ['main','thread']) if (context(target)?.key === snapshot.key) status(target,null);
    return true;
  }
  function resetAttachment(target) { missingFiles[target] = null; }

  function paneSizes() {
    const total = $('#app-shell').clientWidth || window.innerWidth;
    const sidebarMax = Math.max(240,Math.min(520,total-366));
    const sidebar = Math.round(Math.max(240,Math.min(layout.sidebar,sidebarMax)));
    const available = total-sidebar-6;
    const threadMax = Math.max(280,Math.min(600,available-306));
    const defaultThread = Math.max(310,Math.min(470,Math.round(available*.39)));
    const thread = Math.round(Math.max(280,Math.min(layout.thread ?? defaultThread,threadMax)));
    return {sidebar,sidebarMax,thread,threadMax,narrow:window.innerWidth<=760 || available<720};
  }
  function applyPaneLayout() {
    const size = paneSizes();
    $('#app-shell').style.setProperty('--sidebar-width',`${size.sidebar}px`);
    $('.workspace-grid').style.setProperty('--thread-width',`${size.thread}px`);
    $('.workspace-grid').classList.toggle('narrow-thread',size.narrow);
    for (const [name,min,max,value] of [['sidebar',240,size.sidebarMax,size.sidebar],['thread',280,size.threadMax,size.thread]]) {
      const handle = $(`#${name}-resizer`);
      handle.setAttribute('aria-valuemin',min); handle.setAttribute('aria-valuemax',max); handle.setAttribute('aria-valuenow',value);
      handle.setAttribute('aria-valuetext',`${value} pixels`);
    }
  }
  function persistLayout() { if (layoutOwner !== null) write(`${prefix}layout:${layoutOwner}`,layout); }
  function startUser(user) {
    const stored = read(`${prefix}layout:${user.id}`);
    layout = {sidebar:Number.isFinite(stored?.sidebar) ? stored.sidebar : 320, thread:Number.isFinite(stored?.thread) ? stored.thread : null};
    layoutOwner = user.id; applyPaneLayout();
  }
  function bindResizers() {
    let drag = null;
    for (const name of ['sidebar','thread']) {
      const handle = $(`#${name}-resizer`);
      handle.addEventListener('pointerdown',event => {
        if (event.isPrimary === false || (event.pointerType !== 'touch' && event.button !== 0)) return;
        event.preventDefault(); closeMessageActions();
        drag = {name,handle,id:event.pointerId,x:event.clientX,width:paneSizes()[name]};
        handle.setPointerCapture?.(event.pointerId); document.body.classList.add('pane-resizing');
      });
      const reset = () => { layout[name] = name === 'sidebar' ? 320 : null; applyPaneLayout(); persistLayout(); };
      handle.addEventListener('dblclick',reset);
      handle.addEventListener('keydown',event => {
        if (event.key === 'Enter') { event.preventDefault(); reset(); return; }
        if (!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
        event.preventDefault(); const size = paneSizes(), step = event.shiftKey ? 64 : 16;
        const delta = event.key === 'ArrowRight' ? step : -step;
        const min = name === 'sidebar' ? 240 : 280, max = size[name+'Max'];
        layout[name] = event.key === 'Home' ? min : event.key === 'End' ? max : Math.max(min,Math.min(max,size[name]+delta*(name==='thread' ? -1 : 1)));
        applyPaneLayout(); persistLayout();
      });
    }
    document.addEventListener('pointermove',event => {
      if (!drag || event.pointerId !== drag.id) return;
      const size = paneSizes(), min = drag.name === 'sidebar' ? 240 : 280;
      layout[drag.name] = Math.max(min,Math.min(size[drag.name+'Max'],drag.width+(event.clientX-drag.x)*(drag.name==='thread' ? -1 : 1)));
      applyPaneLayout();
    });
    const end = event => {
      if (!drag || (event && event.pointerId !== drag.id)) return;
      drag = null; document.body.classList.remove('pane-resizing'); persistLayout();
    };
    document.addEventListener('pointerup',end); document.addEventListener('pointercancel',end);
    window.addEventListener('blur',() => end()); window.addEventListener('resize',applyPaneLayout);
  }
  function bind() {
    for (const target of ['main','thread']) $(target==='thread' ? '#thread-input' : '#message-input').addEventListener('input',() => saveDraft(target));
    window.addEventListener('pagehide',saveVisibleDrafts);
    document.addEventListener('visibilitychange',() => { if (document.visibilityState==='hidden') saveVisibleDrafts(); });
    bindResizers();
  }
  return {bind,startUser,applyPaneLayout,saveDraft,restoreDraft,saveVisibleDrafts,clearSentDraft,resetAttachment,
    missingAttachment:target=>missingFiles[target], clearFileCache:()=>files.clear()};
})();
