/* Team workspaces share the website session and the core timeline/settings code. */
state.thread = null;
state.threadFile = null;
state.dmSelection = new Map();
state.editorTarget = null;
state.editingMessage = null;
state.scheduleTarget = null;
state.scheduleJob = null;

function showAuth() {
  SurfWorkspace.saveVisibleDrafts();
  closeMessageActions();
  closeThread();
  $('#profile-onboarding').close();
  showSiteAuth();
  SurfWorkspace.clearFileCache();
}

async function startApp(user) {
  SurfWorkspace.startUser(user);
  await startTeamApp(user);
  if (state.me?.id === user.id && !user.profile_complete) {
    $('#onboarding-name').value = '';
    $('#profile-onboarding').showModal();
    $('#onboarding-name').focus();
  }
}

function renderProfileIdentity(user) {
  $('#profile-name').textContent = user.username;
  $('#profile-id').textContent = '@' + user.user_id;
  const picture = $('#profile-avatar'), initial = avatar(user.username, user.user_id);
  picture.textContent = initial.textContent;
  picture.style.backgroundColor = initial.style.backgroundColor;
  picture.style.color = initial.style.color;
  setAvatarPicture(picture, user.has_avatar ? `/api/avatars/users/${user.id}` : '');
}

function renderConversations() {
  const list = $('#conversation-list');
  const query = $('#conversation-search').value.trim().toLocaleLowerCase();
  list.replaceChildren();
  const items = state.conversations.filter(item =>
    (state.filter === 'all' || (state.filter === 'direct' ? item.is_dm : !item.is_dm)) &&
    (!query || conversationName(item).toLocaleLowerCase().includes(query) || item.members.some(member =>
      member.username.toLocaleLowerCase().includes(query) || member.user_id.toLocaleLowerCase().includes(query))));
  for (const [label, isDM] of [['Channels', false], ['Direct messages', true]]) {
    const conversations = items.filter(item => Boolean(item.is_dm) === isDM);
    if (!conversations.length) continue;
    if (!isDM) conversations.sort((a, b) => (a.system_key === 'general' ? -1 : b.system_key === 'general' ? 1 : conversationName(a).localeCompare(conversationName(b))));
    const heading = document.createElement('h3'); heading.className = 'conversation-section'; heading.textContent = label; list.append(heading);
    for (const item of conversations) {
      const button = document.createElement('button'); button.type = 'button';
      button.className = 'conversation-item' + (item.id === state.activeId ? ' active' : '');
      if (item.id === state.activeId) button.setAttribute('aria-current', 'true');
      button.addEventListener('click', () => selectConversation(item.id));
      if (isDM) button.append(conversationAvatar(item, 'avatar conversation-avatar'));
      else {
        const glyph = document.createElement('span'); glyph.className = 'channel-glyph';
        glyph.textContent = item.is_public ? '#' : '🔒'; glyph.setAttribute('aria-hidden', 'true'); button.append(glyph);
      }
      const copy = document.createElement('div'); copy.className = 'conversation-copy';
      const top = document.createElement('div'); top.className = 'conversation-copy-top';
      const title = document.createElement('strong'); title.textContent = conversationName(item); top.append(title);
      const preview = document.createElement('p');
      preview.textContent = item.last_message ? item.last_message.body || (item.last_message.file_name ? '📎 ' + item.last_message.file_name : 'New message') :
        `${item.members.length} members · ${isDM ? 'Private conversation' : item.is_public ? 'Entire team' : 'Invite only'}`;
      copy.append(top, preview); button.append(copy);
      if (item.unread) { const badge = document.createElement('span'); badge.className = 'unread-badge'; badge.textContent = item.unread > 99 ? '99+' : item.unread; button.append(badge); }
      list.append(button);
    }
  }
  if (!items.length) list.append(emptyResult(query ? 'No matching conversations.' : 'Start a DM or create a channel.'));
}

function renderChatHeader(conversation) {
  renderLegacyChatHeader(conversation);
  const allowed = mayPost(conversation);
  $('#message-input').contentEditable = String(allowed);
  $('#message-input').setAttribute('aria-disabled', String(!allowed));
  $('#message-input').dataset.placeholder = allowed ? 'Write a message...' : 'Only channel admins can post announcements.';
  $('#schedule-button').disabled = !allowed;
  if (conversation.kind === 'group') $('#chat-meta').textContent = `${conversation.is_dm ? 'Group DM' : conversation.is_public ? 'Entire team' : 'Private channel'} · ${conversation.members.length} members`;
  if (state.thread) {
    $('#thread-input').contentEditable = String(allowed);
    $('#thread-form').querySelectorAll('button').forEach(button => { button.disabled = !allowed; });
  }
}

async function selectConversation(id) {
  if (!state.conversations.some(item => item.id === id)) return;
  SurfEmojis.close();
  SurfWorkspace.saveDraft('main');
  closeMessageActions();
  if (state.activeId !== id) closeThread();
  $('#message-count').textContent = '';
  const pending = selectTimelineConversation(id);
  if (state.activeId === id) SurfWorkspace.restoreDraft('main');
  await pending;
}

function attachmentCard(attachment) {
  const card = document.createElement('div'); card.className = 'file-card';
  const expired = attachment.expired || (attachment.expires_at && attachment.expires_at <= Date.now() / 1000);
  if (attachment.preview_kind === 'image' && !expired) {
    const preview = document.createElement('button'); preview.type = 'button'; preview.className = 'image-preview-button';
    const image = document.createElement('img'); image.className = 'message-image'; image.alt = attachment.name;
    image.src = appUrl(attachment.preview_url); image.loading = 'lazy'; preview.append(image);
    preview.addEventListener('click', () => previewAttachment(attachment)); card.append(preview);
  }
  const info = document.createElement('div'); info.className = 'file-card-info';
  const name = document.createElement('strong'); name.textContent = attachment.name;
  const size = document.createElement('small'); size.textContent = formatSize(attachment.size); info.append(name, size); card.append(info);
  if (attachment.expires_at) {
    const expiry = document.createElement('small'); expiry.className = 'file-expiry';
    expiry.textContent = expired ? 'Expired · Large files are automatically deleted after 14 days.' : `Automatically deleted ${new Date(attachment.expires_at * 1000).toLocaleString()}`;
    info.append(expiry);
  }
  if (expired) { card.classList.add('file-expired'); return card; }
  const actions = document.createElement('div'); actions.className = 'file-card-actions';
  if (attachment.preview_kind !== 'download') {
    const preview = document.createElement('button'); preview.type = 'button'; preview.className = 'small-action'; preview.textContent = 'Preview';
    preview.addEventListener('click', () => previewAttachment(attachment)); actions.append(preview);
  }
  const download = document.createElement('a'); download.className = 'small-action'; download.textContent = 'Download';
  download.href = appUrl(attachment.url); download.download = attachment.name; actions.append(download); card.append(actions);
  return card;
}

function applyUploadPolicy(policy) {
  state.uploadPolicy = policy;
  $('#upload-limit-hint').textContent = `Files up to ${formatSize(policy.max_file_bytes)}`;
  $('#thread-file-button').title = `Attach any file up to ${formatSize(policy.max_file_bytes)}`;
}

function validateAttachment(file) {
  if (file.size <= state.uploadPolicy.max_file_bytes) return true;
  toast(`Files must be ${formatSize(state.uploadPolicy.max_file_bytes)} or smaller.`);
  return false;
}

function renderAttachmentWarning(target, file) {
  const warning = $(target === 'thread' ? '#thread-attachment-warning' : '#attachment-warning');
  const temporary = file.size > state.uploadPolicy.temporary_file_bytes;
  warning.textContent = temporary ? `This file exceeds ${formatSize(state.uploadPolicy.temporary_file_bytes)} and will be automatically deleted ${state.uploadPolicy.retention_days} days after upload. Teammates can download it before then.` : '';
  warning.classList.toggle('hidden', !temporary);
}

async function previewAttachment(attachment) {
  openModal('preview'); $('#modal-title').textContent = attachment.name;
  const container = $('#preview-content'); container.replaceChildren();
  const kind = attachment.preview_kind;
  if (kind === 'text') {
    container.append(emptyResult('Loading preview…'));
    const request = state.lookupRequest;
    try {
      const data = await api(attachment.text_preview_url);
      if (request !== state.lookupRequest) return;
      container.replaceChildren();
      if (data.kind !== 'text') { container.append(emptyResult('A preview is unavailable. Download this file to open it.')); return; }
      const pre = document.createElement('pre'); pre.className = 'file-text-preview'; pre.textContent = data.text; container.append(pre);
      if (data.truncated) container.append(emptyResult('Showing the first 64 KB. Download for the full file.'));
    } catch (error) { if (request === state.lookupRequest) showError('#modal-error', error.message); }
  } else if (kind === 'image') {
    const image = document.createElement('img'); image.src = appUrl(attachment.preview_url); image.alt = attachment.name; image.className = 'file-preview-image'; container.append(image);
  } else if (['video', 'audio'].includes(kind)) {
    const media = document.createElement(kind); media.controls = true; media.preload = 'metadata'; media.src = appUrl(attachment.preview_url); container.append(media);
    media.addEventListener('error', () => container.append(emptyResult('Your browser cannot preview this format. Download it to open it.')), {once:true});
  } else if (kind === 'pdf') {
    const frame = document.createElement('iframe'); frame.title = attachment.name; frame.src = appUrl(attachment.preview_url); frame.className = 'file-pdf-preview'; frame.setAttribute('sandbox', 'allow-same-origin'); container.append(frame);
  }
  const link = document.createElement('a'); link.className = 'small-action'; link.href = appUrl(attachment.url); link.download = attachment.name; link.textContent = 'Download file'; container.append(link);
}

function createMessageBubble(message) {
  const bubble = createLegacyMessageBubble({...message, body:'', attachment:null, reply_to:null});
  const actions = bubble.querySelector('.message-actions');
  if (message.body || message.rich_body) actions.before(SurfRichText.render(message, renderText));
  if (message.attachment) actions.before(attachmentCard(message.attachment));
  const reply = actions.querySelector('[data-action="reply"]');
  if (reply) reply.textContent = message.thread_root_id ? 'View thread' : 'Reply in thread';
  if (!message.thread_root_id && message.reply_count) {
    const count = document.createElement('button'); count.type = 'button'; count.className = 'thread-count'; count.dataset.action = 'reply';
    count.textContent = `${message.reply_count} ${message.reply_count === 1 ? 'reply' : 'replies'} · Open thread`; actions.before(count);
  }
  if (message.edited_at) { const label = document.createElement('small'); label.className = 'edited-label'; label.textContent = 'edited'; actions.before(label); }
  bubble.tabIndex = 0;
  bubble.setAttribute('role', 'group');
  bubble.setAttribute('aria-label', `Message from ${message.sender_username}`);
  actions.setAttribute('role', 'toolbar');
  actions.setAttribute('aria-label', 'Message actions');
  actions.setAttribute('aria-hidden', 'true');
  for (const [index, button] of [...actions.querySelectorAll('button')].entries()) {
    button.tabIndex = index === 0 ? 0 : -1;
    if (button.dataset.action === 'react') button.setAttribute('aria-label', `React with ${SurfEmojis.label(button.dataset.emoji)}`);
  }
  return bubble;
}

let activeMessageActions = null;
let messagePress = null;
let messageActionsHideTimer = null;
let messageActionsKeyboard = true;
let ignoreMessageFocus = false;
let heldMessageClick = null;

function cancelMessagePress() {
  if (messagePress) {
    clearTimeout(messagePress.timer);
    messagePress.bubble.classList.remove('message-pressing');
  }
  messagePress = null;
}

function closeMessageActions(returnFocus = false) {
  clearTimeout(messageActionsHideTimer);
  cancelMessagePress();
  const active = activeMessageActions;
  activeMessageActions = null;
  if (!active) return;
  active.bubble.classList.remove('actions-open');
  active.toolbar.setAttribute('aria-hidden', 'true');
  if (returnFocus && active.bubble.isConnected) {
    ignoreMessageFocus = true;
    active.bubble.focus({preventScroll:true});
    ignoreMessageFocus = false;
  }
}

function showMessageActions(bubble, mode = 'hover', point = null) {
  clearTimeout(messageActionsHideTimer);
  if (activeMessageActions?.bubble === bubble) {
    if (mode === 'keyboard') activeMessageActions.mode = mode;
    return;
  }
  closeMessageActions();
  const toolbar = bubble.querySelector('.message-actions');
  if (!toolbar || !bubble.isConnected) return;
  [...toolbar.querySelectorAll('button')].forEach((button, index) => { button.tabIndex = index === 0 ? 0 : -1; });
  const frame = bubble.closest('.message-scroll, .thread-scroll')?.getBoundingClientRect();
  const rect = bubble.getBoundingClientRect();
  const leftEdge = Math.max(8, (frame?.left || 0) + 8);
  const rightEdge = Math.min(window.innerWidth - 8, (frame?.right || window.innerWidth) - 8);
  const topEdge = Math.max(8, (frame?.top || 0) + 6);
  const bottomEdge = Math.min(window.innerHeight - 8, (frame?.bottom || window.innerHeight) - 6);
  if (rect.bottom <= topEdge || rect.top >= bottomEdge || rightEdge <= leftEdge) return;
  toolbar.style.maxWidth = `${rightEdge - leftEdge}px`;
  toolbar.style.maxHeight = `${Math.max(44, bottomEdge - topEdge)}px`;
  const menu = toolbar.getBoundingClientRect();
  const left = Math.max(leftEdge, Math.min((point?.x || rect.right) - menu.width, rightEdge - menu.width));
  let top = (point?.y ?? rect.top) - menu.height + (point ? -12 : 6);
  if (top < topEdge && !point) top = rect.bottom - 6;
  top = Math.max(topEdge, Math.min(top, bottomEdge - menu.height));
  toolbar.style.left = `${left}px`;
  toolbar.style.top = `${top}px`;
  activeMessageActions = {bubble, toolbar, mode, point};
  bubble.classList.add('actions-open');
  toolbar.setAttribute('aria-hidden', 'false');
}

function bindMessageActions() {
  document.addEventListener('pointerover', event => {
    if (event.pointerType !== 'mouse' && event.pointerType !== 'pen') return;
    const bubble = event.target.closest('.message-bubble');
    if (bubble) showMessageActions(bubble);
  });
  document.addEventListener('pointerout', event => {
    const active = activeMessageActions;
    if (!active || active.mode !== 'hover' || !active.bubble.contains(event.target) || active.bubble.contains(event.relatedTarget)) return;
    clearTimeout(messageActionsHideTimer);
    messageActionsHideTimer = setTimeout(() => { if (activeMessageActions === active) closeMessageActions(); }, 140);
  });
  document.addEventListener('pointerdown', event => {
    messageActionsKeyboard = false;
    heldMessageClick = null;
    if (event.isPrimary === false) { closeMessageActions(); return; }
    if (activeMessageActions && !activeMessageActions.bubble.contains(event.target)) closeMessageActions();
    cancelMessagePress();
    if (event.pointerType !== 'touch') return;
    const bubble = event.target.closest('.message-bubble');
    if (!bubble || event.target.closest('.message-actions, a, input, textarea, select, video, audio')) return;
    if (event.target.closest('button') && !event.target.closest('.image-preview-button')) return;
    const press = {bubble, pointerId:event.pointerId, x:event.clientX, y:event.clientY, opened:false};
    bubble.classList.add('message-pressing');
    press.timer = setTimeout(() => {
      if (messagePress !== press || !bubble.isConnected) return;
      showMessageActions(bubble, 'hold', {x:press.x, y:press.y});
      press.opened = Boolean(activeMessageActions?.bubble === bubble);
      // showMessageActions cancels the previous pending press; retain this
      // recognized gesture until pointerup so its generated click is consumed.
      messagePress = press;
    }, 450);
    messagePress = press;
  });
  document.addEventListener('pointermove', event => {
    const press = messagePress;
    if (press?.pointerId !== event.pointerId) return;
    if (Math.hypot(event.clientX - press.x, event.clientY - press.y) > 10) {
      if (press.opened) closeMessageActions(); else cancelMessagePress();
    }
  }, {passive:true});
  document.addEventListener('pointerup', event => {
    if (messagePress?.pointerId !== event.pointerId) return;
    if (messagePress.opened) heldMessageClick = {bubble:messagePress.bubble, until:Date.now() + 800};
    cancelMessagePress();
  });
  document.addEventListener('pointercancel', () => {
    const opened = messagePress?.opened;
    cancelMessagePress();
    if (opened) closeMessageActions();
  });
  document.addEventListener('contextmenu', event => {
    if (activeMessageActions?.mode === 'hold' && activeMessageActions.bubble.contains(event.target)) event.preventDefault();
  });
  document.addEventListener('click', event => {
    if (!heldMessageClick || Date.now() > heldMessageClick.until) { heldMessageClick = null; return; }
    if (heldMessageClick.bubble.contains(event.target) && !event.target.closest('.message-actions')) {
      event.preventDefault(); event.stopPropagation(); heldMessageClick = null;
    }
  }, true);
  document.addEventListener('focusin', event => {
    if (ignoreMessageFocus) return;
    const bubble = event.target.closest('.message-bubble');
    if (bubble && (messageActionsKeyboard || event.target.closest('.message-actions'))) showMessageActions(bubble, 'keyboard');
  });
  document.addEventListener('focusout', () => {
    const active = activeMessageActions;
    if (active?.mode === 'keyboard') setTimeout(() => {
      if (activeMessageActions === active && !active.bubble.contains(document.activeElement)) closeMessageActions();
    }, 0);
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Tab') messageActionsKeyboard = true;
    if (event.key === 'Escape' && activeMessageActions) { event.preventDefault(); closeMessageActions(true); return; }
    const bubble = event.target.closest('.message-bubble');
    if (!bubble) return;
    if (event.target === bubble && ['Enter',' '].includes(event.key)) {
      event.preventDefault(); messageActionsKeyboard = true; showMessageActions(bubble, 'keyboard');
      activeMessageActions?.toolbar.querySelector('button')?.focus();
    } else if (event.target.closest('.message-actions') && ['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) {
      event.preventDefault();
      const buttons = [...bubble.querySelectorAll('.message-actions button')];
      const current = buttons.indexOf(event.target);
      const index = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1 : (current + (event.key === 'ArrowRight' ? 1 : -1) + buttons.length) % buttons.length;
      buttons.forEach((button, i) => { button.tabIndex = i === index ? 0 : -1; }); buttons[index]?.focus();
    }
  });
  document.addEventListener('scroll', event => { if (event.target !== activeMessageActions?.toolbar) closeMessageActions(); }, true);
  window.addEventListener('resize', () => closeMessageActions());
  window.addEventListener('blur', () => closeMessageActions());
}

function appendMessage(message, prepend = false) {
  if (message.thread_root_id) { appendThreadMessage(message); return; }
  appendTimelineMessage(message, prepend);
}

// A message can appear both in the timeline and as the open thread's parent.
function updateMessage(message) {
  if (state.messageIds.has(message.id)) state.messageData.set(message.id, message);
  if (state.thread?.root.id === message.id) state.thread.root = message;
  if (state.thread?.messages.has(message.id)) state.thread.messages.set(message.id, message);
  for (const bubble of $$(`.message-bubble[data-message-id="${message.id}"]`)) {
    const previous = activeMessageActions?.bubble === bubble ? activeMessageActions : null;
    if (previous) closeMessageActions();
    const replacement = createMessageBubble(message); bubble.replaceWith(replacement);
    if (previous) showMessageActions(replacement, previous.mode, previous.point);
  }
}

function removeMessage(conversationId, messageId) {
  if (state.activeId !== conversationId) return;
  if (Number(activeMessageActions?.bubble.dataset.messageId) === messageId) closeMessageActions();
  if (state.thread?.root.id === messageId) closeThread();
  state.thread?.messages.delete(messageId);
  for (const bubble of $$(`.message-bubble[data-message-id="${messageId}"]`)) {
    const row = bubble.closest('.message-row, .thread-message'); bubble.remove();
    if (row && !row.querySelector('.message-bubble')) row.remove();
  }
  state.messageIds.delete(messageId); state.messageData.delete(messageId);
  refreshThreadGrouping();
}

function threadMessageNode(message) {
  const row = document.createElement('article'); row.className = 'thread-message';
  row.dataset.messageId = message.id;
  row.dataset.senderId = message.sender_id;
  const header = document.createElement('div'); header.className = 'thread-message-meta';
  header.append(userAvatar({id:message.sender_id, username:message.sender_username, user_id:message.sender_user_id, has_avatar:message.sender_has_avatar}, 'avatar thread-avatar'));
  const name = document.createElement('strong'); name.textContent = message.sender_username;
  const time = document.createElement('time'); time.textContent = timeLabel(message.created_at); header.append(name, time);
  row.append(header, createMessageBubble(message)); return row;
}

function setThreadContinuation(row, previous) {
  const continues = Boolean(previous && previous.dataset.senderId === row.dataset.senderId);
  row.classList.toggle('thread-message-continuation', continues);
  row.querySelector('.thread-message-meta').hidden = continues;
}

function refreshThreadGrouping() {
  let previous = null;
  for (const row of $('#thread-messages').children) {
    setThreadContinuation(row, previous);
    previous = row;
  }
}

function closeThread() {
  SurfEmojis.close();
  SurfWorkspace.saveDraft('thread');
  if (activeMessageActions?.bubble.closest('#thread-panel')) closeMessageActions();
  state.thread = null; state.threadRequest = (state.threadRequest || 0) + 1;
  $('#thread-panel').classList.add('hidden'); $('.workspace-grid').classList.remove('thread-open');
  $('#thread-root').replaceChildren(); $('#thread-messages').replaceChildren(); $('#thread-input').replaceChildren(); clearThreadFile();
}

async function openThread(rootId, highlightId = null) {
  const cid = state.activeId;
  closeThread();
  const request = state.threadRequest;
  try {
    const data = await api(`/api/conversations/${cid}/threads/${rootId}`);
    if (state.activeId !== cid || request !== state.threadRequest) return;
    state.thread = {cid, root:data.root, messages:new Map(), last:0, hasMore:data.has_more};
    $('#thread-root').replaceChildren(threadMessageNode(data.root));
    $('#thread-panel').classList.remove('hidden'); $('.workspace-grid').classList.add('thread-open');
    SurfWorkspace.applyPaneLayout();
    SurfWorkspace.restoreDraft('thread');
    for (const message of data.messages) appendThreadMessage(message);
    $('#thread-more').classList.toggle('hidden', !data.has_more);
    updateMessage(data.root); renderChatHeader(activeConversation());
    if (highlightId) {
      while (state.thread?.hasMore && !state.thread.messages.has(highlightId)) await loadThreadReplies();
      const target = $(`#thread-messages .message-bubble[data-message-id="${highlightId}"]`);
      target?.scrollIntoView({block:'center'}); target?.classList.add('message-highlight');
    } else $('#thread-scroll').scrollTop = $('#thread-scroll').scrollHeight;
    $('#thread-input').focus();
  } catch (error) { if (request === state.threadRequest) toast(error.message); }
}

function appendThreadMessage(message) {
  const thread = state.thread;
  if (!thread || message.conversation_id !== thread.cid || message.thread_root_id !== thread.root.id || thread.messages.has(message.id)) return;
  // Preserve ordering when the first page of a long thread is still being loaded.
  if (thread.hasMore && message.id > thread.last && thread.last && thread.messages.size >= 100) return;
  thread.messages.set(message.id, message); thread.last = Math.max(thread.last, message.id);
  const list = $('#thread-messages'), row = threadMessageNode(message);
  setThreadContinuation(row, list.lastElementChild);
  list.append(row);
}

async function loadThreadReplies() {
  const thread = state.thread;
  if (!thread || thread.loading) return;
  thread.loading = true;
  try {
    const data = await api(`/api/conversations/${thread.cid}/threads/${thread.root.id}?after=${thread.last}`);
    if (state.thread !== thread) return;
    // Paging advances the cursor; live messages wait until all preceding replies have loaded.
    thread.hasMore = false;
    for (const message of data.messages) appendThreadMessage(message);
    thread.hasMore = data.has_more; $('#thread-more').classList.toggle('hidden', !data.has_more); updateMessage(data.root);
  } catch (error) { if (state.thread === thread) toast(error.message); }
  finally { thread.loading = false; }
}

async function sync() {
  await syncTimeline();
  if (!state.me) return;
  if (state.thread && state.thread.cid !== state.activeId) { closeThread(); return; }
  if (state.thread && !state.thread.hasMore) await loadThreadReplies();
}

function openSocket() {
  if (!state.me) return;
  const socket = new WebSocket(`${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}${basePath}/ws`);
  state.socket = socket;
  socket.onmessage = async event => {
    if (!state.me || state.socket !== socket) return;
    let payload; try { payload = JSON.parse(event.data); } catch { return; }
    try {
      if (payload.type === 'message') {
        const message = payload.message, shouldScroll = nearBottom();
        if (message.thread_root_id || !state.historyMode) appendMessage(message);
        if (message.conversation_id === state.activeId) {
          if (!message.thread_root_id && !state.historyMode && (shouldScroll || message.sender_id === state.me.id)) scrollToBottom();
          if (message.thread_root_id && state.thread?.root.id === message.thread_root_id) $('#thread-scroll').scrollTop = $('#thread-scroll').scrollHeight;
          await markRead();
        } else await refreshConversations();
      } else if (payload.type === 'message_update') updateMessage(payload.message);
      else if (payload.type === 'message_deleted') {
        for (const id of payload.message_ids || [payload.message_id]) removeMessage(payload.conversation_id, id);
      } else if (payload.type === 'presence') updateAvailability(Number(payload.user_id), Boolean(payload.available));
      else if (payload.type === 'typing') setRemoteTyping(Number(payload.conversation_id), Number(payload.user_id), payload.username || 'Someone', Boolean(payload.is_typing));
      else if (payload.type === 'avatar') updateUserAvatar(Number(payload.user_id));
      else if (payload.type === 'refresh') { await refreshConversations(); if (!state.activeId) closeThread(); }
    } catch { /* The next poll recovers missed updates. */ }
  };
  socket.onclose = () => { if (state.me && state.socket === socket) state.reconnect = setTimeout(openSocket, 2500); };
}

async function onMessageAction(event) {
  const button = event.target.closest('[data-action]'); if (!button) return;
  const id = Number(button.closest('.message-bubble').dataset.messageId);
  const message = state.messageData.get(id) || state.thread?.messages.get(id) || (state.thread?.root.id === id ? state.thread.root : null);
  if (!message) return;
  if (['reply','edit','delete'].includes(button.dataset.action)) closeMessageActions();
  const cid = message.conversation_id;
  try {
    if (button.dataset.action === 'reply') {
      if (state.thread?.root.id === (message.thread_root_id || id)) $('#thread-input').focus();
      else await openThread(message.thread_root_id || id);
    } else if (button.dataset.action === 'edit') {
      state.editingMessage = message; openModal('edit');
      const editor = $('#edit-message-editor'); editor.replaceChildren();
      if (message.rich_body) editor.innerHTML = message.rich_body; else editor.textContent = message.body;
      editor.focus();
    } else if (button.dataset.action === 'delete') {
      if (!window.confirm(message.reply_count ? 'Delete this message and its entire thread?' : 'Delete this message?')) return;
      await api(`/api/conversations/${cid}/messages/${id}`, {method:'DELETE'});
      removeMessage(cid, id);
      if (message.thread_root_id) await loadThreadReplies();
    } else if (button.dataset.action === 'pin') {
      const data = await api(`/api/conversations/${cid}/messages/${id}/pin`, {method:'PATCH', body:{pinned:!message.pinned}}); updateMessage(data.message);
    } else if (button.dataset.action === 'react') {
      const data = await api(`/api/conversations/${cid}/messages/${id}/reactions`, {method:'POST', body:{emoji:button.dataset.emoji}}); updateMessage(data.message);
    } else if (button.dataset.action === 'more-reactions') {
      await SurfEmojis.open(button, {cid,messageId:id});
    }
  } catch (error) { toast(error.message); }
}

function clearThreadFile() {
  SurfWorkspace.resetAttachment('thread');
  state.threadFile = null; $('#thread-file-input').value = ''; $('#thread-attachment').classList.add('hidden');
  $('#thread-attachment-warning').classList.add('hidden');
}

async function submitComposer(target, scheduledAt = null) {
  const ownerId = state.me?.id;
  const isThread = target === 'thread', cid = state.activeId, root = isThread ? state.thread?.root.id : null;
  if (!cid || !mayPost() || (isThread && !root)) return false;
  if (state.historyMode && !isThread) { toast('Return to latest messages before posting.'); return false; }
  const editor = $(isThread ? '#thread-input' : '#message-input'), file = isThread ? state.threadFile : state.file;
  if (SurfWorkspace.missingAttachment(target)) { toast('Reattach the draft file or remove it before sending.'); return false; }
  const body = SurfRichText.plain(editor), rich = SurfRichText.html(editor);
  if (file && !validateAttachment(file)) return false;
  if (!body && !file) { toast('Write a message or attach a file first.'); return false; }
  if (body.length > 20000) { toast('Messages can contain up to 20,000 characters.'); return false; }
  const draft = SurfWorkspace.saveDraft(target);
  const form = new FormData(); form.append('body', body); form.append('rich_body', rich);
  if (root) form.append('thread_root_id', root);
  if (file) form.append('file', file);
  if (scheduledAt) form.append('scheduled_at', scheduledAt);
  const buttons = $$(isThread ? '#thread-form button' : '#message-form button'); buttons.forEach(button => { button.disabled = true; });
  editor.contentEditable = 'false'; clearTimeout(state.typingTimeout); sendTyping(false);
  try {
    const result = await api(`/api/conversations/${cid}/messages`, {method:'POST', body:form});
    const clearDraft = SurfWorkspace.clearSentDraft(draft);
    if (state.me?.id === ownerId && state.activeId === cid && (!isThread || state.thread?.root.id === root)) {
      // Keep a draft typed during the request rather than clearing it accidentally.
      if (clearDraft) {
        editor.replaceChildren();
        if (isThread && state.threadFile === file) clearThreadFile();
        if (!isThread && state.file === file) clearAttachment();
      }
      if (result.message) { appendMessage(result.message); if (!isThread) scrollToBottom(); }
      if (result.thread) updateMessage(result.thread);
      $('#message-count').textContent = '';
    }
    if (result.scheduled) toast(`Message scheduled for ${new Date(scheduledAt * 1000).toLocaleString()}.`);
    await refreshConversations(); return true;
  } catch (error) { toast(error.message); return false; }
  finally {
    editor.contentEditable = String(mayPost()); buttons.forEach(button => { button.disabled = !mayPost(); });
  }
}

async function sendMessage(event) { event.preventDefault(); await submitComposer('main'); }

function openModal(name) {
  SurfEmojis.close();
  closeMessageActions();
  if (!['code','link','edit'].includes(name)) state.editorTarget = null;
  const titles = {
    dm:['PRIVATE CONVERSATION','New direct message'], group:['TEAM WORKSPACE','Create a channel'],
    explore:['ENTIRE TEAM','Team channels'], details:['CONVERSATION','Details'], link:['MESSAGE TOOLS','Insert a link'],
    search:['MESSAGE HISTORY','Search messages'], pins:['SAVED FOR THE TEAM','Pinned messages'], code:['MESSAGE TOOLS','Insert code'],
    schedule:['SEND LATER','Schedule message'], scheduled:['YOUR OUTBOX','Scheduled messages'], preview:['ATTACHMENT','File preview'], edit:['YOUR MESSAGE','Edit message']
  };
  state.lookupRequest++;
  $('#modal-kicker').textContent = titles[name][0]; $('#modal-title').textContent = titles[name][1];
  $$('.modal-section').forEach(section => section.classList.add('hidden'));
  $(`#${name}-modal`).classList.remove('hidden'); $('#modal-backdrop').classList.remove('hidden'); showError('#modal-error','');
  if (name === 'dm') { state.dmSelection.clear(); $('#dm-selected').replaceChildren(); $('#user-search').value = ''; $('#start-dm').disabled = true; searchUsers(); $('#user-search').focus(); }
  if (name === 'group') {
    state.groupInviteSelection.clear(); renderSelectedUsers($('#group-invite-selected'), state.groupInviteSelection);
    $('#group-invite-search').value = ''; $('#group-invite-results').replaceChildren(); $('#group-name').focus();
  }
  if (name === 'explore') { $('#group-search').value = ''; searchPublicGroups(); }
  if (name === 'details') renderDetails();
  if (name === 'search') {
    $('#message-query').value = ''; $('#search-start').value = ''; $('#search-end').value = '';
    $('#search-scope').value = state.activeId ? 'current' : 'all'; $('#message-search-results').replaceChildren(); $('#search-more').classList.add('hidden'); $('#message-query').focus();
  }
  if (name === 'pins') loadPins();
  if (name === 'scheduled') loadScheduled();
  if (name === 'link') { $('#link-label').value = window.getSelection()?.toString() || ''; $('#link-url').value = ''; $('#link-url').focus(); }
  if (name === 'code') { $('#code-value').value = window.getSelection()?.toString() || ''; $('#code-value').focus(); }
}

function insertText(text) { SurfRichText.command($('#message-input'), 'insertText', text); }
function addLink(event) {
  event.preventDefault();
  try {
    SurfRichText.link(state.editorTarget || $('#message-input'), $('#link-label').value.trim(), $('#link-url').value.trim());
    const editing = state.editorTarget?.id === 'edit-message-editor';
    if (editing) openModal('edit'); else closeModal();
  } catch (error) { showError('#modal-error', error.message); }
}

async function searchUsers() {
  const query = $('#user-search').value.trim(), request = ++state.lookupRequest;
  try {
    const data = await api(`/api/users?query=${encodeURIComponent(query)}`);
    if (request !== state.lookupRequest) return;
    const results = $('#user-results'); results.replaceChildren();
    for (const user of data.users) {
      const row = resultRow(user.username, 'Team member', user.user_id, state.dmSelection.has(user.id) ? 'Remove' : 'Add', () => {
        if (state.dmSelection.has(user.id)) state.dmSelection.delete(user.id); else state.dmSelection.set(user.id, user);
        renderDMSelection(); searchUsers();
      });
      row.querySelector('.avatar').replaceWith(userAvatar(user, 'avatar result-avatar')); results.append(row);
    }
    if (!data.users.length) results.append(emptyResult('No matching team members.'));
  } catch (error) { if (request === state.lookupRequest) showError('#modal-error', error.message); }
}

function renderDMSelection() {
  const selected = $('#dm-selected'); selected.replaceChildren();
  for (const user of state.dmSelection.values()) {
    const chip = document.createElement('button'); chip.type = 'button'; chip.className = 'member-chip';
    chip.append(userAvatar(user, 'avatar chip-avatar')); const label = document.createElement('span'); label.textContent = user.username + ' ×'; chip.append(label);
    chip.addEventListener('click', () => { state.dmSelection.delete(user.id); renderDMSelection(); searchUsers(); }); selected.append(chip);
  }
  $('#start-dm').disabled = !state.dmSelection.size;
  $('#start-dm').textContent = state.dmSelection.size > 1 ? `Start group DM (${state.dmSelection.size + 1})` : 'Start direct message';
}

let inviteLookup = 0;
function renderSelectedUsers(container, selection, onChange) {
  container.replaceChildren();
  for (const user of selection.values()) {
    const chip = document.createElement('button'); chip.type = 'button'; chip.className = 'member-chip';
    chip.append(userAvatar(user, 'avatar chip-avatar')); const label = document.createElement('span'); label.textContent = user.username + ' ×'; chip.append(label);
    chip.title = `Remove ${user.username}`;
    chip.addEventListener('click', () => { selection.delete(user.id); renderSelectedUsers(container, selection, onChange); onChange?.(); });
    container.append(chip);
  }
}

async function searchInviteUsers(input, results, selection, selected, onChange) {
  const query = input.value.trim(), request = ++inviteLookup;
  try {
    const data = await api(`/api/users?query=${encodeURIComponent(query)}`);
    if (request !== inviteLookup || input.value.trim() !== query) return;
    results.replaceChildren();
    for (const user of data.users) {
      const row = resultRow(user.username, 'Team member', user.user_id, selection.has(user.id) ? 'Selected' : 'Add', () => {
        if (!selection.has(user.id)) selection.set(user.id, user);
        renderSelectedUsers(selected, selection, onChange); onChange?.();
        searchInviteUsers(input, results, selection, selected, onChange);
      });
      row.querySelector('.avatar').replaceWith(userAvatar(user, 'avatar result-avatar'));
      if (selection.has(user.id)) row.querySelector('button').disabled = true;
      results.append(row);
    }
    if (!data.users.length) results.append(emptyResult(query ? 'No matching display names.' : 'No teammates available.'));
  } catch (error) { showError('#modal-error', error.message); }
}

function renderDetails() {
  const conversation = activeConversation(); if (!conversation) return;
  const content = $('#details-content'); content.replaceChildren();
  const summary = document.createElement('div'); summary.className = 'details-summary';
  const title = document.createElement('strong'); title.textContent = conversationName(conversation); summary.append(title, document.createElement('br'));
  summary.append(document.createTextNode(conversation.is_dm ? 'Private direct conversation' : conversation.is_public ? 'Every enabled team member has access.' : 'Only invited members have access. Any participant can invite or remove members.'));
  content.append(summary);
  if (conversation.description) { const description = document.createElement('p'); description.className = 'group-description'; description.textContent = conversation.description; content.append(description); }
  for (const member of conversation.members) {
    const row = document.createElement('div'); row.className = 'member-row'; row.append(userAvatar(member));
    const copy = document.createElement('div'); copy.className = 'result-copy';
    const name = document.createElement('strong'); name.textContent = member.username + (member.id === state.me.id ? ' (you)' : '');
    const id = document.createElement('small'); id.textContent = '@' + member.user_id; copy.append(name, id); row.append(copy);
    if (['owner','admin'].includes(member.role)) {
      const role = document.createElement('span'); role.className = 'member-role'; role.textContent = member.role; row.append(role);
    }
    if (managesGroup(conversation) && member.id !== state.me.id && member.role !== 'owner' && (conversation.role === 'owner' || state.me.is_moderator)) {
      const promote = document.createElement('button'); promote.type = 'button'; promote.className = 'small-action'; promote.textContent = member.role === 'admin' ? 'Make member' : 'Make admin';
      promote.addEventListener('click', () => changeRole(member, member.role === 'admin' ? 'member' : 'admin')); row.append(promote);
    }
    if (conversation.can_remove_members && member.id !== state.me.id) {
      const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'small-action'; remove.textContent = 'Remove';
      remove.addEventListener('click', async () => {
        if (!window.confirm(`Remove ${member.username} from this private conversation?`)) return;
        try { await api(`/api/groups/${conversation.id}/members/${member.id}`, {method:'DELETE'}); await refreshConversations(); renderDetails(); }
        catch (error) { showError('#modal-error', error.message); }
      }); row.append(remove);
    }
    content.append(row);
  }
  $('#invite-form').classList.toggle('hidden', !conversation.can_invite || conversation.is_public);
  state.inviteSelection = new Map(); $('#invite-selected').replaceChildren(); $('#invite-results').replaceChildren(); $('#invite-search').value = '';
  $('#invite-form button[type="submit"]').disabled = true;
  $('#invite-form button[type="submit"]').textContent = 'Invite selected';
  $('#invite-search').oninput = () => searchInviteUsers($('#invite-search'), $('#invite-results'), state.inviteSelection, $('#invite-selected'), () => {
    const button = $('#invite-form button[type="submit"]'); button.disabled = !state.inviteSelection.size;
    button.textContent = state.inviteSelection.size ? `Invite selected (${state.inviteSelection.size})` : 'Invite selected';
  });
  if (managesGroup(conversation)) renderGroupSettings(conversation, content);
  if (conversation.can_remove_members) {
    const leave = document.createElement('button'); leave.type = 'button'; leave.className = 'small-action leave-group'; leave.textContent = 'Leave conversation';
    leave.addEventListener('click', async () => {
      if (!window.confirm('Leave this conversation? A participant can invite you back.')) return;
      try { await api(`/api/groups/${conversation.id}/leave`, {method:'POST'}); closeModal(); closeThread(); await refreshConversations(); }
      catch (error) { showError('#modal-error', error.message); }
    }); content.append(leave);
  }
}

function renderGroupSettings(conversation, content) {
  const form = document.createElement('form'); form.className = 'group-settings-form';
  form.innerHTML = '<h3>Channel settings</h3><label for="edit-group-name">Name</label><input id="edit-group-name" maxlength="60" minlength="2" required><label for="edit-group-description">Description</label><textarea id="edit-group-description" maxlength="500" rows="3"></textarea><label class="check-row"><input id="edit-group-public" type="checkbox"> Include the entire team</label><p class="field-hint">Existing members keep access if you make this private.</p><label class="check-row"><input id="edit-group-announcements" type="checkbox"> Only the owner and admins can post</label><button type="submit" class="primary-button">Save settings</button>';
  form.querySelector('#edit-group-name').value = conversation.name || conversationName(conversation);
  form.querySelector('#edit-group-name').disabled = Boolean(conversation.system_key);
  form.querySelector('#edit-group-description').value = conversation.description || '';
  form.querySelector('#edit-group-public').checked = conversation.is_public;
  form.querySelector('#edit-group-public').disabled = Boolean(conversation.system_key || conversation.is_dm);
  form.querySelector('#edit-group-announcements').checked = conversation.announcement_only;
  form.addEventListener('submit', async event => {
    event.preventDefault();
    try {
      await api(`/api/groups/${conversation.id}`, {method:'PATCH', body:{name:form.querySelector('#edit-group-name').value,
        description:form.querySelector('#edit-group-description').value, is_public:form.querySelector('#edit-group-public').checked,
        announcement_only:form.querySelector('#edit-group-announcements').checked}});
      await refreshConversations(); renderDetails(); toast('Channel settings saved.');
    } catch (error) { showError('#modal-error', error.message); }
  }); content.append(form);
}

function messageResult(message) {
  const card = document.createElement('article'); card.className = 'message-result';
  const meta = document.createElement('small');
  const conversation = state.conversations.find(item => item.id === message.conversation_id);
  meta.textContent = `${conversation ? conversationName(conversation) + ' · ' : ''}${message.sender_username} · ${new Date(message.created_at * 1000).toLocaleString()}${message.thread_root_id ? ' · Thread reply' : ''}`;
  card.append(meta); if (message.body) card.append(SurfRichText.render(message, renderText));
  if (message.attachment) card.append(attachmentCard(message.attachment));
  const view = document.createElement('button'); view.type = 'button'; view.className = 'small-action'; view.textContent = message.thread_root_id ? 'View in thread' : 'View in conversation';
  view.addEventListener('click', async () => {
    closeModal();
    if (state.activeId !== message.conversation_id) await selectConversation(message.conversation_id);
    if (message.thread_root_id) await openThread(message.thread_root_id, message.id); else await jumpToMessage(message.id);
  }); card.append(view); return card;
}

async function searchMessages(more = false) {
  const request = ++state.lookupRequest;
  if (!more) {
    state.searchCursor = null;
    state.searchParams = {query:$('#message-query').value.trim(), start:$('#search-start').value, end:$('#search-end').value, scope:$('#search-scope').value, cid:state.activeId};
    $('#message-search-results').replaceChildren();
  }
  const search = state.searchParams; if (!search) return;
  const params = new URLSearchParams({query:search.query});
  for (const key of ['start','end']) if (search[key]) params.set(key, Math.floor(new Date(search[key]).getTime() / 1000));
  if (more && state.searchCursor) params.set('before', state.searchCursor);
  const path = search.scope === 'all' || !search.cid ? '/api/search' : `/api/conversations/${search.cid}/search`;
  $('#search-more').classList.add('hidden');
  try {
    const data = await api(`${path}?${params}`);
    if (request !== state.lookupRequest) return;
    for (const message of data.messages) $('#message-search-results').append(messageResult(message));
    if (!data.messages.length && !more) $('#message-search-results').append(emptyResult('No messages match these filters.'));
    state.searchCursor = data.messages.at(-1)?.id; $('#search-more').classList.toggle('hidden', !data.has_more);
  } catch (error) { if (request === state.lookupRequest) showError('#modal-error', error.message); }
}

function localDateValue(timestamp) {
  const date = new Date(timestamp * 1000); return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0,16);
}

function scheduleComposer(target) {
  const editor = $(target === 'thread' ? '#thread-input' : '#message-input');
  if (!SurfRichText.plain(editor) && !(target === 'thread' ? state.threadFile : state.file)) { toast('Write a message or attach a file first.'); return; }
  state.scheduleTarget = target; state.scheduleJob = null; openModal('schedule');
  $('#schedule-time').min = localDateValue(Date.now() / 1000 + 60); $('#schedule-time').value = localDateValue(Date.now() / 1000 + 3600);
}

async function loadScheduled() {
  const request = ++state.lookupRequest;
  $('#scheduled-results').replaceChildren(emptyResult('Loading scheduled messages…'));
  try {
    const data = await api('/api/scheduled'); if (request !== state.lookupRequest) return;
    const results = $('#scheduled-results'); results.replaceChildren();
    for (const job of data.scheduled) {
      const card = document.createElement('article'); card.className = 'scheduled-card';
      const heading = document.createElement('strong'), conversation = state.conversations.find(item => item.id === job.conversation_id);
      heading.textContent = `${conversation ? conversationName(conversation) : 'Conversation'}${job.thread_root_id ? ' · Thread' : ''}`;
      const time = document.createElement('p'); time.className = 'scheduled-status'; time.textContent = `${job.status === 'queued' ? 'Scheduled' : job.status === 'sent' ? 'Sent' : 'Could not send'} · ${new Date(job.scheduled_at * 1000).toLocaleString()}`;
      const body = document.createElement('p'); body.textContent = job.body || job.file_name || 'Attachment'; card.append(heading, time, body);
      if (job.file_expires_at) {
        const expiry = document.createElement('p'); expiry.className = 'file-expiry';
        expiry.textContent = `Attachment expires ${new Date(job.file_expires_at * 1000).toLocaleString()}`; card.append(expiry);
      }
      if (job.error) { const error = document.createElement('p'); error.className = 'form-error'; error.textContent = job.error; card.append(error); }
      if (['queued','failed'].includes(job.status)) {
        const actions = document.createElement('div'); actions.className = 'scheduled-actions';
        const reschedule = document.createElement('button'); reschedule.type = 'button'; reschedule.className = 'small-action'; reschedule.textContent = 'Change time';
        reschedule.addEventListener('click', () => { state.scheduleJob = job.id; openModal('schedule'); $('#schedule-time').min = localDateValue(Date.now()/1000 + 60); $('#schedule-time').value = localDateValue(Math.max(job.scheduled_at, Date.now()/1000 + 3600)); });
        const cancel = document.createElement('button'); cancel.type = 'button'; cancel.className = 'small-action'; cancel.textContent = 'Cancel message';
        cancel.addEventListener('click', async () => { try { await api(`/api/scheduled/${job.id}`, {method:'DELETE'}); await loadScheduled(); } catch (error) { showError('#modal-error', error.message); } });
        actions.append(reschedule, cancel); card.append(actions);
      }
      results.append(card);
    }
    if (!data.scheduled.length) results.append(emptyResult('Your scheduled messages will appear here.'));
  } catch (error) { if (request === state.lookupRequest) showError('#modal-error', error.message); }
}

function bindTeamEvents() {
  SurfEmojis.init();
  SurfWorkspace.bind();
  bindMessageActions();
  let groupInviteTimer;
  $('#group-invite-search').addEventListener('input', () => {
    clearTimeout(groupInviteTimer);
    groupInviteTimer = setTimeout(() => searchInviteUsers($('#group-invite-search'), $('#group-invite-results'), state.groupInviteSelection,
      $('#group-invite-selected'), () => {}), 200);
  });
  for (const editor of $$('.rich-editor')) SurfRichText.init(editor);
  for (const toolbar of $$('.rich-toolbar')) {
    const editor = $('#' + toolbar.dataset.editor);
    toolbar.addEventListener('mousedown', event => { SurfRichText.remember(editor); state.editorTarget = editor; if (event.target.closest('button')) event.preventDefault(); });
    toolbar.addEventListener('click', event => {
      const button = event.target.closest('button'); if (!button) return;
      state.editorTarget = editor;
      if (button.dataset.format) {
        const dash = button.dataset.format === 'dashList'; SurfRichText.command(editor, dash ? 'insertUnorderedList' : button.dataset.format);
        const list = window.getSelection()?.anchorNode?.parentElement?.closest('ul');
        if (list && ['dashList','insertUnorderedList'].includes(button.dataset.format)) { if (dash) list.dataset.listStyle = 'dash'; else delete list.dataset.listStyle; }
      } else if (button.hasAttribute('data-code')) openModal('code');
      else if (button.hasAttribute('data-link')) openModal('link');
      else if (button.hasAttribute('data-emoji-picker')) SurfEmojis.open(button, {editor});
    });
    toolbar.querySelector('[data-text-color]')?.addEventListener('input', event => SurfRichText.command(editor, 'foreColor', event.target.value));
  }
  $('#code-form').addEventListener('submit', event => {
    event.preventDefault(); const editor = state.editorTarget || $('#message-input');
    SurfRichText.code(editor, $('#code-language').value, $('#code-value').value);
    if (editor.id === 'edit-message-editor') openModal('edit'); else closeModal();
  });
  $('#message-input').addEventListener('input', () => { const count = SurfRichText.plain($('#message-input')).length; $('#message-count').textContent = count > 16000 ? `${count.toLocaleString()} / 20,000` : ''; });
  $('#thread-form').addEventListener('submit', async event => { event.preventDefault(); await submitComposer('thread'); });
  $('#thread-input').addEventListener('keydown', handleComposerKeydown);
  $('#thread-messages').addEventListener('click', onMessageAction); $('#thread-root').addEventListener('click', onMessageAction);
  $('#close-thread').addEventListener('click', closeThread); $('#thread-more').addEventListener('click', loadThreadReplies);
  $('#thread-file-button').addEventListener('click', () => $('#thread-file-input').click());
  $('#thread-file-input').addEventListener('change', () => {
    const file = $('#thread-file-input').files[0]; if (!file) return;
    if (!validateAttachment(file)) { clearThreadFile(); SurfWorkspace.saveDraft('thread'); return; }
    state.threadFile = file; $('#thread-file-name').textContent = `${file.name} · ${formatSize(file.size)}`; $('#thread-attachment').classList.remove('hidden');
    renderAttachmentWarning('thread', file);
    SurfWorkspace.saveDraft('thread');
  });
  $('#remove-thread-file').addEventListener('click', () => { clearThreadFile(); SurfWorkspace.saveDraft('thread'); });
  $('#schedule-button').addEventListener('click', () => scheduleComposer('main')); $('#thread-schedule').addEventListener('click', () => scheduleComposer('thread'));
  $('#schedule-form').addEventListener('submit', async event => {
    event.preventDefault(); const due = Math.floor(new Date($('#schedule-time').value).getTime()/1000);
    if (!due || due <= Date.now()/1000) { showError('#modal-error','Choose a future date and time.'); return; }
    const button = $('#schedule-form button'); button.disabled = true;
    try {
      if (state.scheduleJob) { await api(`/api/scheduled/${state.scheduleJob}`, {method:'PATCH', body:{scheduled_at:due}}); openModal('scheduled'); }
      else if (await submitComposer(state.scheduleTarget, due)) closeModal();
    } catch (error) { showError('#modal-error', error.message); }
    finally { button.disabled = false; }
  });
  $('#scheduled-list-button').addEventListener('click', () => openModal('scheduled'));
  $('#global-search-button').addEventListener('click', () => { openModal('search'); $('#search-scope').value = 'all'; });
  $('#apply-search-filters').addEventListener('click', () => searchMessages());
  $('#start-dm').addEventListener('click', async () => {
    $('#start-dm').disabled = true;
    try {
      const data = await api('/api/conversations/direct', {method:'POST', body:{user_ids:[...state.dmSelection.values()].map(user => user.user_id)}});
      closeModal(); await refreshConversations(); await selectConversation(data.conversation.id);
    } catch (error) { showError('#modal-error', error.message); }
    finally { $('#start-dm').disabled = false; }
  });
  $('#edit-message-form').addEventListener('submit', async event => {
    event.preventDefault(); const message = state.editingMessage; if (!message) return;
    try {
      const data = await api(`/api/conversations/${message.conversation_id}/messages/${message.id}`, {method:'PATCH', body:{body:SurfRichText.plain($('#edit-message-editor')), rich_body:SurfRichText.html($('#edit-message-editor'))}});
      updateMessage(data.message); closeModal();
    } catch (error) { showError('#modal-error', error.message); }
  });
  $('#settings-avatar-button').addEventListener('click', () => $('#profile-avatar-input').click());
  $('#onboarding-avatar').addEventListener('click', () => $('#profile-avatar-input').click());
  $('#profile-onboarding').addEventListener('cancel', event => event.preventDefault());
  $('#onboarding-form').addEventListener('submit', async event => {
    event.preventDefault(); $('#onboarding-error').textContent = '';
    try {
      const data = await api('/api/me/profile', {method:'PATCH', body:{username:$('#onboarding-name').value.trim(), user_id:state.me.user_id}});
      state.me = data.user; renderProfileIdentity(data.user); $('#profile-onboarding').close();
      await refreshConversations(); await refreshSettings();
    } catch (error) { $('#onboarding-error').textContent = error.message; }
  });
}

bindEvents();
bindTeamEvents();
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
  if (state.settings?.theme === 'system') applyAppearance('system', state.settings.accent_color);
});
resumeSiteSession();
