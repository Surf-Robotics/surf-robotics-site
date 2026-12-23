/* Per-member browser drafts and adjustable workspace panes. */
window.SurfWorkspace = (() => {
  const records = new Map(), files = new Map();
  const missingFiles = {main:null, thread:null};
  const prefix = `surf-chat:v1:${basePath}:`;
  const draftDbName = `surf-chat-drafts:${basePath || '/'}`;
  const draftFileStore = 'draft-files';
  let draftDbPromise = null, persistenceRequested = false;
  const fileJobs = new Map(), fileRevisions = new Map();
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
  function openDraftDb() {
    if (!window.indexedDB) return Promise.reject(new Error('This browser does not support saved file drafts.'));
    if (!draftDbPromise) draftDbPromise = new Promise((resolve,reject) => {
      let request;
      try { request = indexedDB.open(draftDbName,1); }
      catch (error) { draftDbPromise = null; reject(error); return; }
      request.onupgradeneeded = () => {
        if (!request.result.objectStoreNames.contains(draftFileStore)) request.result.createObjectStore(draftFileStore,{keyPath:'key'});
      };
      request.onsuccess = () => {
        const db = request.result;
        db.onversionchange = () => { db.close(); draftDbPromise = null; };
        resolve(db);
      };
      request.onerror = () => { draftDbPromise = null; reject(request.error || new Error('Could not open saved file drafts.')); };
      request.onblocked = () => { draftDbPromise = null; reject(new Error('Saved file drafts are busy in another chat tab.')); };
    });
    return draftDbPromise;
  }
  function transactionDone(transaction) {
    return new Promise((resolve,reject) => {
      transaction.oncomplete = () => resolve();
      transaction.onabort = transaction.onerror = () => reject(transaction.error || new Error('Could not save the draft file.'));
    });
  }
  function queueFileJob(key, operation) {
    const prior = fileJobs.get(key) || Promise.resolve();
    const job = prior.catch(() => {}).then(operation);
    fileJobs.set(key,job);
    const clean = () => { if (fileJobs.get(key) === job) fileJobs.delete(key); };
    job.then(clean,clean);
    return job;
  }
  function saveAttachmentFile(key,file) {
    const revision = (fileRevisions.get(key) || 0) + 1; fileRevisions.set(key,revision);
    if (!persistenceRequested && navigator.storage?.persist) {
      persistenceRequested = true;
      try { Promise.resolve(navigator.storage.persist()).catch(() => {}); } catch { /* Persistent storage is optional. */ }
    }
    return queueFileJob(key,async () => {
      if (fileRevisions.get(key) !== revision) return false;
      const db = await openDraftDb();
      if (fileRevisions.get(key) !== revision) return false;
      const transaction = db.transaction(draftFileStore,'readwrite'), done = transactionDone(transaction);
      transaction.objectStore(draftFileStore).put({key,blob:file.slice(0,file.size,file.type),name:file.name,type:file.type || '',size:file.size,lastModified:file.lastModified || 0});
      await done;
      return fileRevisions.get(key) === revision;
    });
  }
  function deleteAttachmentFile(key) {
    fileRevisions.set(key,(fileRevisions.get(key) || 0) + 1);
    return queueFileJob(key,async () => {
      const db = await openDraftDb();
      const transaction = db.transaction(draftFileStore,'readwrite'), done = transactionDone(transaction);
      transaction.objectStore(draftFileStore).delete(key);
      await done;
    });
  }
  async function loadAttachmentFile(key) {
    const db = await openDraftDb();
    const transaction = db.transaction(draftFileStore,'readonly'), done = transactionDone(transaction);
    let result = null;
    const request = transaction.objectStore(draftFileStore).get(key);
    request.onsuccess = () => { result = request.result || null; };
    await done;
    return result;
  }
  function recordFor(key) {
    if (records.has(key)) return records.get(key);
    const stored = read(key);
    if (!stored || typeof stored.html !== 'string' || stored.html.length > 1000000) return null;
    const attachment = stored.attachment && typeof stored.attachment.name === 'string' && Number.isFinite(stored.attachment.size)
      ? {name:stored.attachment.name.slice(0,160), size:Math.max(0,stored.attachment.size)} : null;
    const record = {html:stored.html, attachment, persisted:true, filePersisted:attachment ? null : true, filePending:false}; records.set(key,record); return record;
  }
  function status(target, record, restored = false) {
    const node = $(target === 'thread' ? '#thread-draft-status' : '#message-draft-status');
    const text = !record ? '' : record.attachment && record.filePending ? 'Saving attached file…' : record.attachment && !record.filePersisted ? (record.persisted ? 'Draft text saved · file not saved' : 'Draft kept in this tab · file not saved') : record.attachment ? (restored ? 'Draft and file restored' : record.persisted ? 'Draft and file saved' : 'Draft kept in this tab') : !record.persisted ? 'Draft kept in this tab' : restored ? 'Draft restored' : 'Draft saved';
    if (node.textContent !== text) node.textContent = text;
  }
  function refreshStatus(key,record) {
    for (const target of ['main','thread']) if (context(target)?.key === key) status(target,record);
  }
  function persistDraftFile(key,file) {
    const record = records.get(key);
    if (record) { record.filePending = true; record.filePersisted = false; refreshStatus(key,record); }
    saveAttachmentFile(key,file).then(saved => {
      const current = records.get(key);
      if (!current?.attachment || files.get(key) !== file) return;
      current.filePending = false; current.filePersisted = saved; refreshStatus(key,current);
    }).catch(() => {
      const current = records.get(key);
      if (!current?.attachment || files.get(key) !== file) return;
      current.filePending = false; current.filePersisted = false; refreshStatus(key,current);
    });
  }
  function saveDraft(target) {
    const ctx = context(target); if (!ctx) return null;
    const file = target === 'thread' ? state.threadFile : state.file;
    const attachment = file ? {name:file.name, size:file.size} : missingFiles[target];
    const html = SurfRichText.html(ctx.editor);
    let record = recordFor(ctx.key);
    if (!SurfRichText.plain(ctx.editor) && !attachment) {
      records.delete(ctx.key); files.delete(ctx.key); write(ctx.key,null);
      if (record?.attachment) deleteAttachmentFile(ctx.key).catch(() => {});
      status(target,null); return {key:ctx.key, record:null};
    }
    const sameAttachment = JSON.stringify(record?.attachment) === JSON.stringify(attachment);
    if (!record || record.html !== html || !sameAttachment || (file && files.get(ctx.key) !== file)) {
      const previous = record;
      record = {html, attachment, persisted:false,
        filePersisted:attachment ? (sameAttachment ? previous?.filePersisted ?? null : false) : true,
        filePending:attachment ? (sameAttachment && Boolean(previous?.filePending)) : false};
      record.persisted = html.length <= 1000000 && write(ctx.key,{html,attachment}); records.set(ctx.key,record);
      if (previous?.attachment && !attachment) { files.delete(ctx.key); deleteAttachmentFile(ctx.key).catch(() => {}); }
    }
    else if (!record.persisted && html.length <= 1000000) record.persisted = write(ctx.key,{html,attachment});
    if (file) {
      const changedFile = files.get(ctx.key) !== file;
      files.set(ctx.key,file); missingFiles[target] = null;
      if (changedFile) persistDraftFile(ctx.key,file);
    }
    else if (!attachment) files.delete(ctx.key);
    status(target,record); return {key:ctx.key,record};
  }
  function saveVisibleDrafts() { saveDraft('main'); saveDraft('thread'); }
  async function flushVisibleDrafts() {
    saveVisibleDrafts();
    for (const target of ['main','thread']) {
      const ctx = context(target), file = target === 'thread' ? state.threadFile : state.file;
      const record = ctx && records.get(ctx.key);
      if (file && record?.attachment && !record.filePersisted && !record.filePending) persistDraftFile(ctx.key,file);
    }
    while (fileJobs.size) await Promise.allSettled([...fileJobs.values()]);
  }
  async function restoreDraft(target) {
    const ctx = context(target); if (!ctx) return;
    let record = recordFor(ctx.key);
    if (target === 'thread') clearThreadFile(); else clearAttachment();
    ctx.editor.replaceChildren();
    if (record) SurfRichText.restore(ctx.editor,record.html);
    if (record?.attachment) {
      let file = files.get(ctx.key);
      if (!file) {
        try {
          const stored = await loadAttachmentFile(ctx.key);
          if (context(target)?.key !== ctx.key) return;
          const latest = records.get(ctx.key) || record;
          if (JSON.stringify(latest.attachment) !== JSON.stringify(record.attachment)) {
            if (latest.attachment) return restoreDraft(target);
            status(target,latest,true); return;
          }
          record = latest;
          file = files.get(ctx.key);
          if (!file && stored?.blob && stored.size === record.attachment.size) {
            file = new File([stored.blob],stored.name || record.attachment.name,{type:stored.type || '',lastModified:stored.lastModified || 0});
            files.set(ctx.key,file);
          }
        } catch { /* Show the draft text and let the member reattach the file. */ }
      }
      if (context(target)?.key !== ctx.key) return;
      const current = records.get(ctx.key) || record;
      if (JSON.stringify(current.attachment) !== JSON.stringify(record.attachment)) {
        if (current.attachment) return restoreDraft(target);
        status(target,current,true); return;
      }
      record = current;
      if (target === 'thread') state.threadFile = file || null; else state.file = file || null;
      missingFiles[target] = file ? null : record.attachment;
      $(target === 'thread' ? '#thread-file-name' : '#attachment-name').textContent = `${file ? '' : 'Reattach: '}${record.attachment.name} · ${formatSize(record.attachment.size)}`;
      $(target === 'thread' ? '#thread-attachment' : '#attachment-chip').classList.remove('hidden');
      if (file) { current.filePersisted = true; current.filePending = false; renderAttachmentWarning(target,file); }
      else {
        current.filePersisted = false;
        const warning = $(target === 'thread' ? '#thread-attachment-warning' : '#attachment-warning');
        warning.textContent = `This draft file is not available in saved browser storage. Reattach “${record.attachment.name}” before sending, or remove it from this draft.`;
        warning.classList.remove('hidden');
      }
      status(target,current,true);
      if (target === 'main') {
        const count = SurfRichText.plain(ctx.editor).length;
        $('#message-count').textContent = count > 16000 ? `${count.toLocaleString()} / 20,000` : '';
      }
      return;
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
    if (snapshot.record?.attachment) deleteAttachmentFile(snapshot.key).catch(() => {});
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
  return {bind,startUser,applyPaneLayout,saveDraft,restoreDraft,saveVisibleDrafts,flushVisibleDrafts,clearSentDraft,resetAttachment,
    missingAttachment:target=>missingFiles[target]};
})();
