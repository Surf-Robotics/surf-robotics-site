const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const basePath = document.querySelector('meta[name="chat-base-path"]').content;
const appUrl = path => basePath && !path.startsWith(basePath + '/') ? basePath + path : path;
const siteOrigin = document.querySelector('meta[name="surf-site-origin"]').content;
const state = { me: null, conversations: [], activeId: null, messageIds: new Set(), latestId: 0, oldestId: 0, filter: 'all', file: null, replyTo: null, socket: null, poll: null, reconnect: null, selection: null, settings: null, view: 'auth', isTyping: false, typingTimeout: null, typingUsers: new Map(), typingTimers: new Map(), avatarRevision: 0, groupInviteSelection: new Map(), inviteSelection: null };
const palette = [
  ['#e8f6fa', '#0a4a5e'], ['#e7f3ee', '#25735d'], ['#fdf0ee', '#b24738'],
  ['#dceff5', '#0d6b87'], ['#fdf8ec', '#80651e'], ['#f6e6c4', '#71591c']
];
state.messageData = new Map();
state.historyMode = false;
state.searchCursor = null;
state.searchQuery = '';
state.lookupRequest = 0;
state.uploadPolicy = {max_file_bytes:1024 * 1024 * 1024, temporary_file_bytes:25 * 1024 * 1024, retention_days:14};

function activeConversation() { return state.conversations.find(item => item.id === state.activeId); }
function managesGroup(conversation = activeConversation()) {
  return Boolean(conversation?.kind === 'group' && (['owner', 'admin'].includes(conversation.role) || state.me?.is_moderator));
}
function mayPost(conversation = activeConversation()) {
  return Boolean(conversation && (!conversation.announcement_only || managesGroup(conversation)));
}

function resetReply() { state.replyTo = null; $('#replying-to')?.remove(); }


async function api(path, options = {}, retryCsrf = true) {
  const init = { credentials: 'same-origin', ...options };
  if (state.csrfToken && !['GET', 'HEAD'].includes((init.method || 'GET').toUpperCase())) {
    init.headers = { ...(init.headers || {}), 'X-CSRF-Token': state.csrfToken };
  }
  if (init.body && !(init.body instanceof FormData) && typeof init.body !== 'string') {
    init.headers = { 'Content-Type': 'application/json', ...(init.headers || {}) };
    init.body = JSON.stringify(init.body);
  }
  let response;
  try { response = await fetch(appUrl(path), init); }
  catch { throw new Error('Could not reach the server. Check your connection.'); }
  const data = await response.json().catch(() => ({}));
  if (typeof data.csrf_token === 'string') state.csrfToken = data.csrf_token;
  if (data.upload_policy) applyUploadPolicy(data.upload_policy);
  if (response.status === 403 && response.headers.get('X-Chat-CSRF-Refresh') === '1' && retryCsrf) {
    const previousId = state.me?.id;
    const refreshed = await api('/api/me', {}, false);
    if (previousId && previousId !== refreshed.user.id) {
      showAuth();
      state.csrfToken = refreshed.csrf_token;
      await startApp(refreshed.user);
      throw new Error('Your website account changed. Please try again.');
    }
    return api(path, options, false);
  }
  if (!response.ok) {
    const detail = typeof data.detail === 'string' ? data.detail : 'Something went wrong. Please try again.';
    if (response.status === 401 && !path.includes('/api/auth/')) showAuth();
    const error = new Error(detail);
    error.status = response.status;
    throw error;
  }
  return data;
}

function showError(selector, message) {
  const element = $(selector);
  element.textContent = message;
  element.classList.toggle('hidden', !message);
}


let toastTimer;
function toast(message) {
  const element = $('#toast');
  element.textContent = message;
  element.classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => element.classList.add('hidden'), 3500);
}


function showSiteAuth() {
  document.documentElement.dataset.theme = 'light';
  document.body.classList.remove('chat-authenticated');
  sendTyping(false);
  state.me = null;
  state.csrfToken = null;
  state.settings = null;
  state.view = 'auth';
  state.activeId = null;
  state.conversations = [];
  state.messageIds.clear();
  state.messageData.clear();
  state.historyMode = false;
  resetReply();
  closeModal();
  $('#message-list').replaceChildren();
  $('#message-input').replaceChildren();
  clearAttachment();
  state.typingUsers.clear();
  for (const timer of state.typingTimers.values()) clearTimeout(timer);
  state.typingTimers.clear();
  clearTimeout(state.typingTimeout);
  state.isTyping = false;
  if (state.socket) state.socket.close();
  clearInterval(state.poll);
  clearTimeout(state.reconnect);
  $('#app-shell').classList.add('hidden');
  $('#app-shell').classList.remove('show-chat');
  $('#settings-view').classList.add('hidden');
  $('#auth-screen').classList.remove('hidden');
  $('#auth-session-status').textContent = 'Sign in on the Surf Robotics website to open the member chat.';
}

async function resumeSiteSession() {
  $('#auth-session-status').textContent = 'Checking your Surf Robotics session...';
  showError('#auth-error', '');
  try {
    const data = await api('/api/me');
    await startApp(data.user);
  } catch (error) {
    showAuth();
    if (error.status !== 401) showError('#auth-error', error.message);
  }
}

function showMainView(view) {
  state.view = view;
  for (const [name, id] of Object.entries({ empty: 'empty-state', chat: 'chat-view', settings: 'settings-view' })) {
    $('#' + id).classList.toggle('hidden', name !== view);
  }
  $('#app-shell').classList.toggle('show-chat', view !== 'empty');
}

async function startTeamApp(user) {
  document.body.classList.add('chat-authenticated');
  state.me = user;
  $('#auth-screen').classList.add('hidden');
  $('#app-shell').classList.remove('hidden');
  const profileAvatar = $('#profile-avatar');
  const initial = avatar(user.username, user.user_id);
  profileAvatar.style.backgroundColor = initial.style.backgroundColor;
  profileAvatar.style.color = initial.style.color;
  profileAvatar.textContent = initial.textContent;
  setAvatarPicture(profileAvatar, user.has_avatar ? `/api/avatars/users/${user.id}` : '');
  $('#profile-name').textContent = user.username;
  $('#profile-id').textContent = '@' + user.user_id;
  showMainView('empty');
  await Promise.all([refreshConversations(), refreshSettings()]);
  if (state.me !== user) return;
  // Login may finish after the user has already chosen Settings or a chat.
  if (state.view === 'empty' && state.conversations.length && window.innerWidth > 760) await selectConversation((state.conversations.find(item => item.system_key === 'general') || state.conversations[0]).id);
  openSocket();
  clearInterval(state.poll);
  state.poll = setInterval(sync, 7000);
}

function hashString(value) {
  let hash = 0;
  for (const char of value) hash = ((hash * 31) + char.charCodeAt(0)) >>> 0;
  return hash;
}

function avatar(name, seed, classes = 'avatar', id = '') {
  const element = document.createElement('div');
  element.className = classes;
  if (id) element.id = id;
  const colors = palette[hashString(seed || name) % palette.length];
  element.style.backgroundColor = colors[0];
  element.style.color = colors[1];
  element.textContent = (name || '?').trim().slice(0, 1).toLocaleUpperCase();
  return element;
}

function setAvatarPicture(element, url) {
  if (url) url = appUrl(url);
  if (!element) return;
  element.style.backgroundImage = url ? `url("${url}?v=${state.avatarRevision}")` : '';
  element.classList.toggle('has-picture', Boolean(url));
  if (url) element.textContent = '';
}

function userAvatar(user, classes = 'avatar', id = '') {
  const element = avatar(user?.username, user?.user_id, classes, id);
  if (user?.has_avatar) setAvatarPicture(element, `/api/avatars/users/${user.id}`);
  return element;
}

function conversationAvatar(conversation, classes = 'avatar', id = '') {
  if (conversation?.has_avatar) {
    const element = avatar(conversationName(conversation), conversationSeed(conversation), classes, id);
    setAvatarPicture(element, `/api/avatars/conversations/${conversation.id}`);
    return element;
  }
  if (conversation?.kind === 'direct') return userAvatar(otherPerson(conversation), classes, id);
  return avatar(conversationName(conversation), conversationSeed(conversation), classes, id);
}

function otherPerson(conversation) {
  return conversation.members.find(member => member.id !== state.me.id) || conversation.members[0];
}

function conversationName(conversation) {
  if (conversation.kind === 'direct') return otherPerson(conversation)?.username || 'Direct message';
  if (conversation.is_dm) return conversation.name || conversation.members.filter(member => member.id !== state.me?.id).map(member => member.username).join(', ') || 'Group DM';
  return '#' + (conversation.channel_slug || conversation.name);
}

function conversationSeed(conversation) {
  return conversation.kind === 'direct' ? otherPerson(conversation)?.user_id || '' : 'group:' + conversation.id;
}

function dateLabel(timestamp) {
  const date = new Date(timestamp * 1000);
  const today = new Date();
  if (date.toDateString() === today.toDateString()) return date.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  return date.toLocaleDateString([], { month: 'short', day: 'numeric' });
}

function timeLabel(timestamp) {
  return new Date(timestamp * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

async function refreshConversations() {
  if (!state.me) return;
  const data = await api('/api/conversations');
  const previous = activeConversation();
  state.conversations = data.conversations;
  renderConversations();
  if (state.activeId) {
    const active = state.conversations.find(item => item.id === state.activeId);
    if (active) {
      renderChatHeader(active);
      if (previous?.role !== active.role || previous?.announcement_only !== active.announcement_only) {
        for (const message of state.messageData.values()) updateMessage(message);
      }
    }
    else {
      SurfWorkspace.saveVisibleDrafts();
      state.activeId = null;
      state.messageIds.clear();
      state.messageData.clear();
      $('#message-list').replaceChildren();
      resetReply();
      clearAttachment();
      closeModal();
      if (state.view === 'chat') showMainView('empty');
    }
  }
}

function applyAppearance(theme, accent) {
  const resolved = theme === 'system' ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : theme;
  document.documentElement.dataset.theme = resolved;
  document.documentElement.dataset.accent = accent || 'purple';
  $$('.accent-options button').forEach(button => button.classList.toggle('selected', button.dataset.accent === accent));
}

async function loadSettings() {
  const user = state.me;
  const data = await api('/api/settings');
  if (state.me !== user) return;
  state.settings = data;
  $('#profile-display-name').value = user.username;
  $('#profile-user-id').value = user.user_id;
  $('#anonymous-toggle').checked = data.allow_anonymous_name;
  $('#theme-select').value = data.theme;
  $('#enter-key-behavior').value = data.enter_to_send === false ? 'newline' : 'send';
  updateComposerKeyboardHint();
  applyAppearance(data.theme, data.accent_color);
  $('#profile-link-row').classList.toggle('hidden', !data.allow_anonymous_name);
  $('#profile-link-text').textContent = `${location.origin}${appUrl('/profile/' + state.me.user_id)}`;
}

async function refreshSettings() {
  const user = state.me;
  const status = $('#settings-status');
  const retry = $('#settings-retry');
  const controls = $('#settings-controls');
  controls.disabled = true;
  status.textContent = 'Loading your settings…';
  status.classList.remove('hidden', 'form-error');
  retry.classList.add('hidden');
  try {
    await loadSettings();
    if (state.me !== user) return;
    controls.disabled = false;
    status.classList.add('hidden');
  } catch (error) {
    if (state.me !== user) return;
    status.textContent = error.status === 404
      ? 'Settings are unavailable on this server. Stop the server, restart run.bat, and refresh this page.'
      : error.message;
    status.classList.add('form-error');
    retry.classList.remove('hidden');
  }
}

async function saveSettings() {
  const settings = { allow_anonymous_name: $('#anonymous-toggle').checked, theme: $('#theme-select').value,
    accent_color: state.settings?.accent_color || 'purple', enter_to_send: $('#enter-key-behavior').value === 'send' };
  try {
    await api('/api/settings', { method: 'PUT', body: settings });
    state.settings = { ...state.settings, ...settings };
    updateComposerKeyboardHint();
    applyAppearance(settings.theme, settings.accent_color);
    $('#profile-link-row').classList.toggle('hidden', !settings.allow_anonymous_name);
    toast('Settings saved.');
  } catch (error) {
    $('#enter-key-behavior').value = state.settings?.enter_to_send === false ? 'newline' : 'send';
    toast(error.message);
  }
}

function updateComposerKeyboardHint() {
  const enterSends = state.settings?.enter_to_send !== false;
  const hint = enterSends ? 'Enter to send · Shift+Enter for a new line' : 'Ctrl/⌘+Enter to send · Enter for a new line';
  $('#message-keyboard-hint').textContent = hint;
  $('#thread-keyboard-hint').textContent = hint;
  for (const editor of [$('#message-input'), $('#thread-input')]) editor.setAttribute('enterkeyhint', enterSends ? 'send' : 'enter');
  $('#send-button').title = enterSends ? 'Send message (Enter)' : 'Send message (Ctrl/⌘+Enter)';
}

function handleComposerKeydown(event) {
  if (!['Enter','Return'].includes(event.key) || event.isComposing || event.keyCode === 229 || event.shiftKey || event.altKey) return;
  if (event.ctrlKey || event.metaKey || state.settings?.enter_to_send !== false) {
    event.preventDefault();
    if (!event.repeat) event.currentTarget.closest('form').requestSubmit();
  }
}

function openSettings() {
  showMainView('settings');
  refreshSettings();
}

function closeSettings() {
  showMainView(state.activeId ? 'chat' : 'empty');
}

async function saveProfile(event) {
  event.preventDefault();
  const button = $('#profile-form button'); button.disabled = true;
  try {
    const result = await api('/api/me/profile', { method: 'PATCH', body: {
      username: $('#profile-display-name').value, user_id: $('#profile-user-id').value
    } });
    state.me = result.user;
    renderProfileIdentity(result.user);
    await refreshConversations();
    await refreshSettings();
    toast('Chat profile saved.');
  } catch (error) { toast(error.message); }
  finally { button.disabled = false; }
}


function renderLegacyChatHeader(conversation) {
  const allowed = mayPost(conversation);
  $('#message-input').disabled = !allowed;
  $('#send-button').disabled = !allowed;
  $('#file-button').disabled = !allowed;
  $('#message-input').placeholder = allowed ? 'Write a message...' : 'Only group admins can post announcements.';
  const picture = conversationAvatar(conversation, 'avatar header-avatar', 'chat-avatar');
  if (conversation.kind === 'direct' && otherPerson(conversation)?.available) picture.classList.add('available');
  $('#chat-avatar').replaceWith(picture);
  $('#chat-name').textContent = conversationName(conversation);
  const meta = $('#chat-meta');
  meta.replaceChildren();
  if (conversation.kind === 'direct') {
    const person = otherPerson(conversation);
    const dot = document.createElement('span');
    dot.className = 'status-dot' + (person.available ? ' online' : '');
    dot.setAttribute('aria-hidden', 'true');
    meta.append(dot, document.createTextNode(person.available ? 'Available' : 'Offline'));
  } else {
    const onlineOthers = conversation.members.filter(member => member.id !== state.me.id && member.available).length;
    meta.textContent = `${conversation.is_public ? 'Public group' : 'Private group'} · ${conversation.members.length} member${conversation.members.length === 1 ? '' : 's'} · ${onlineOthers} others online`;
  }
  renderTypingIndicator();
}

async function selectTimelineConversation(id) {
  const conversation = state.conversations.find(item => item.id === id);
  if (!conversation) return;
  sendTyping(false);
  $('#message-input').replaceChildren();
  clearAttachment();
  resetReply();
  state.historyMode = false;
  $('#latest-messages').classList.add('hidden');
  clearTimeout(state.typingTimeout);
  state.activeId = id;
  state.messageIds = new Set();
  state.messageData.clear();
  state.latestId = 0;
  state.oldestId = 0;
  $('#message-list').replaceChildren();
  $('#load-older').classList.add('hidden');
  showMainView('chat');
  renderChatHeader(conversation);
  renderConversations();
  try {
    const data = await api(`/api/conversations/${id}/messages`);
    if (state.activeId !== id) return;
    for (const message of data.messages) appendMessage(message);
    $('#load-older').classList.toggle('hidden', data.messages.length < 50);
    scrollToBottom();
    await markRead();
  } catch (error) { toast(error.message); }
}

function safeLink(value) {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) ? url.href : null;
  } catch { return null; }
}

function renderText(text) {
  const paragraph = document.createElement('p');
  const pattern = /(\*\*[^*\n]+\*\*|~~[^~\n]+~~|`[^`\n]+`|\*[^*\n]+\*|\[[^\]\n]+\]\(https?:\/\/[^\s)]+\)|https?:\/\/[^\s<]+)/g;
  let position = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index > position) paragraph.append(document.createTextNode(text.slice(position, match.index)));
    const token = match[0];
    let node;
    if (token.startsWith('**')) { node = document.createElement('strong'); node.textContent = token.slice(2, -2); }
    else if (token.startsWith('~~')) { node = document.createElement('s'); node.textContent = token.slice(2, -2); }
    else if (token.startsWith('`')) { node = document.createElement('code'); node.textContent = token.slice(1, -1); }
    else if (token.startsWith('*')) { node = document.createElement('em'); node.textContent = token.slice(1, -1); }
    else if (token.startsWith('[')) {
      const parsed = /^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/.exec(token);
      const url = parsed && safeLink(parsed[2]);
      if (url) { node = document.createElement('a'); node.href = url; node.target = '_blank'; node.rel = 'noopener noreferrer'; node.textContent = parsed[1]; }
    } else {
      const url = safeLink(token);
      if (url) { node = document.createElement('a'); node.href = url; node.target = '_blank'; node.rel = 'noopener noreferrer'; node.textContent = token; }
    }
    paragraph.append(node || document.createTextNode(token));
    position = match.index + token.length;
  }
  paragraph.append(document.createTextNode(text.slice(position)));
  return paragraph;
}

function formatSize(bytes) {
  return bytes < 1024 ? `${bytes} B` : bytes < 1024 * 1024 ? `${(bytes / 1024).toFixed(1)} KB` : bytes < 1024 ** 3 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}

function createLegacyMessageBubble(message) {
  const bubble = document.createElement('div');
  bubble.className = 'message-bubble';
  bubble.dataset.messageId = String(message.id);
  bubble.dataset.senderUsername = message.sender_username;
  if (message.reply_to) {
    const quote = document.createElement('button'); quote.type = 'button'; quote.className = 'reply-quote';
    quote.textContent = `↪ ${message.reply_to.sender_username}: ${message.reply_to.body || 'Attachment'}`;
    quote.addEventListener('click', () => jumpToMessage(message.reply_to.id));
    bubble.append(quote);
  }
  if (message.body) bubble.append(renderText(message.body));
  if (message.attachment) {
    const attachment = message.attachment;
    if (attachment.type.startsWith('image/')) {
      const link = document.createElement('a');
      link.href = attachment.url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.title = attachment.name;
      const image = document.createElement('img');
      image.className = 'message-image';
      image.src = attachment.url;
      image.alt = attachment.name;
      image.loading = 'lazy';
      link.append(image);
      bubble.append(link);
    } else {
      const link = document.createElement('a');
      link.className = 'attachment-link';
      link.href = attachment.url;
      const glyph = document.createElement('span');
      glyph.className = 'file-glyph';
      glyph.textContent = '📄';
      const info = document.createElement('span');
      const name = document.createElement('strong');
      name.textContent = attachment.name;
      const size = document.createElement('small');
      size.textContent = formatSize(attachment.size);
      info.append(name, size);
      link.append(glyph, info);
      bubble.append(link);
    }
  }
  const actions = document.createElement('div'); actions.className = 'message-actions';
  if (message.pinned) {
    const label = document.createElement('span'); label.className = 'pinned-label'; label.textContent = 'Pinned';
    bubble.prepend(label);
  }
  const reply = document.createElement('button'); reply.type = 'button'; reply.dataset.action = 'reply'; reply.textContent = '↩ Reply';
  if (mayPost()) actions.append(reply);
  if (message.sender_id === state.me.id) {
    const edit = document.createElement('button'); edit.type = 'button'; edit.dataset.action = 'edit'; edit.textContent = '✎ Edit';
    const remove = document.createElement('button'); remove.type = 'button'; remove.dataset.action = 'delete'; remove.textContent = 'Delete';
    if (mayPost()) actions.append(edit);
    actions.append(remove);
  } else if (managesGroup()) {
    const remove = document.createElement('button'); remove.type = 'button'; remove.dataset.action = 'delete'; remove.textContent = 'Delete';
    actions.append(remove);
  }
  if (activeConversation()) {
    const pin = document.createElement('button'); pin.type = 'button'; pin.dataset.action = 'pin'; pin.dataset.pinned = String(Boolean(message.pinned));
    pin.textContent = message.pinned ? 'Unpin' : 'Pin'; actions.append(pin);
  }
  const reactionCodes = new Set(['👍', '❤️', '😂', '😮', '😢', ...(message.reactions || []).map(item => item.emoji)]);
  for (const emoji of reactionCodes) {
    const reaction = message.reactions?.find(item => item.emoji === emoji);
    const button = document.createElement('button'); button.type = 'button'; button.dataset.action = 'react'; button.dataset.emoji = emoji;
    button.append(SurfEmojis.glyph(emoji));
    if (reaction) { const count = document.createElement('span'); count.textContent = ` ${reaction.count}`; button.append(count); }
    actions.append(button);
  }
  const moreReactions = document.createElement('button'); moreReactions.type = 'button'; moreReactions.dataset.action = 'more-reactions';
  moreReactions.textContent = '\u263a+'; moreReactions.setAttribute('aria-label','Add reaction');
  moreReactions.setAttribute('aria-haspopup','dialog'); moreReactions.setAttribute('aria-expanded','false'); actions.append(moreReactions);
  bubble.append(actions);
  return bubble;
}

function appendTimelineMessage(message, prepend = false) {
  if (state.activeId !== message.conversation_id || state.messageIds.has(message.id)) return;
  state.messageIds.add(message.id);
  state.messageData.set(message.id, message);
  state.latestId = Math.max(state.latestId, message.id);
  state.oldestId = state.oldestId ? Math.min(state.oldestId, message.id) : message.id;
  const timestamp = Number(message.created_at);
  const list = $('#message-list');
  const neighbor = prepend ? list.firstElementChild : list.lastElementChild;
  const neighborTimestamp = Number(neighbor?.dataset[prepend ? 'firstTimestamp' : 'lastTimestamp']);
  const canCombine = neighbor && Number(neighbor.dataset.senderId) === Number(message.sender_id) &&
    Number.isFinite(neighborTimestamp) && Math.abs(timestamp - neighborTimestamp) <= 300;
  const bubble = createMessageBubble(message);
  if (canCombine) {
    const bubbles = neighbor.querySelector('.message-bubbles');
    if (prepend) {
      bubbles.prepend(bubble);
      neighbor.dataset.firstTimestamp = String(timestamp);
    } else {
      bubbles.append(bubble);
      neighbor.dataset.lastTimestamp = String(timestamp);
    }
    neighbor.querySelector('.message-time').textContent = timeLabel(timestamp);
    return;
  }

  const own = message.sender_id === state.me.id;
  const row = document.createElement('div');
  row.className = 'message-row' + (own ? ' own' : '');
  row.dataset.messageId = String(message.id);
  row.dataset.senderId = String(message.sender_id);
  row.dataset.firstTimestamp = String(timestamp);
  row.dataset.lastTimestamp = String(timestamp);
  row.append(userAvatar({ id: message.sender_id, username: message.sender_username,
    user_id: message.sender_user_id, has_avatar: message.sender_has_avatar }, 'avatar message-avatar'));
  const content = document.createElement('div');
  content.className = 'message-content';
  if (!own && state.conversations.find(item => item.id === state.activeId)?.kind === 'group') {
    const sender = document.createElement('div');
    sender.className = 'message-sender';
    sender.textContent = `${message.sender_username} · @${message.sender_user_id}`;
    content.append(sender);
  }
  const bubbles = document.createElement('div');
  bubbles.className = 'message-bubbles';
  bubbles.append(bubble);
  const time = document.createElement('div');
  time.className = 'message-time';
  time.textContent = timeLabel(timestamp);
  content.append(bubbles, time);
  row.append(content);
  if (prepend) list.prepend(row);
  else list.append(row);
}

function scrollToBottom() { const element = $('#message-scroll'); element.scrollTop = element.scrollHeight; }
function nearBottom() { const element = $('#message-scroll'); return element.scrollHeight - element.scrollTop - element.clientHeight < 120; }

async function markRead() {
  if (!state.activeId) return;
  const id = state.activeId;
  await api(`/api/conversations/${id}/read`, { method: 'POST' });
  if (state.activeId === id) await refreshConversations();
}

async function loadOlder() {
  if (!state.activeId || !state.oldestId) return;
  const id = state.activeId;
  const scroll = $('#message-scroll');
  const oldHeight = scroll.scrollHeight;
  try {
    const data = await api(`/api/conversations/${id}/messages?before=${state.oldestId}`);
    if (state.activeId !== id) return;
    for (let index = data.messages.length - 1; index >= 0; index--) appendMessage(data.messages[index], true);
    $('#load-older').classList.toggle('hidden', data.messages.length < 50);
    scroll.scrollTop = scroll.scrollHeight - oldHeight + scroll.scrollTop;
  } catch (error) { toast(error.message); }
}

async function syncTimeline() {
  if (!state.me) return;
  try {
    const identity = await api('/api/me');
    if (state.me && state.me.id !== identity.user.id) {
      showAuth();
      state.csrfToken = identity.csrf_token;
      await startApp(identity.user);
      return;
    }
    if (state.activeId && !state.historyMode) {
      const id = state.activeId;
      const data = await api(`/api/conversations/${id}/messages?after=${state.latestId}`);
      if (state.activeId === id && data.messages.length) {
        const shouldScroll = nearBottom();
        for (const message of data.messages) appendMessage(message);
        if (shouldScroll) scrollToBottom();
        await markRead();
      }
    }
    await refreshConversations();
  } catch (error) { if (state.me) toast(error.message); }
}

function sendTyping(isTyping) {
  const changed = state.isTyping !== isTyping;
  state.isTyping = isTyping;
  if (!changed || !state.activeId || state.socket?.readyState !== WebSocket.OPEN) return;
  try {
    state.socket.send(JSON.stringify({ type: 'typing', conversation_id: state.activeId, is_typing: isTyping }));
  } catch { /* A reconnect will restore the connection state. */ }
}

function handleTypingInput() {
  clearTimeout(state.typingTimeout);
  if (SurfRichText.plain($('#message-input'))) {
    sendTyping(true);
    state.typingTimeout = setTimeout(() => sendTyping(false), 1300);
  } else {
    sendTyping(false);
  }
}

function setRemoteTyping(conversationId, userId, username, isTyping) {
  const key = `${conversationId}:${userId}`;
  clearTimeout(state.typingTimers.get(key));
  state.typingTimers.delete(key);
  let users = state.typingUsers.get(conversationId);
  if (!users) { users = new Map(); state.typingUsers.set(conversationId, users); }
  if (isTyping) {
    users.set(userId, username);
    state.typingTimers.set(key, setTimeout(() => setRemoteTyping(conversationId, userId, username, false), 6000));
  } else {
    users.delete(userId);
    if (!users.size) state.typingUsers.delete(conversationId);
  }
  if (state.activeId === conversationId) renderTypingIndicator();
}

function renderTypingIndicator() {
  const indicator = $('#chat-typing');
  if (!indicator) return;
  const users = [...(state.typingUsers.get(state.activeId) || new Map())]
    .filter(([id]) => Number(id) !== Number(state.me?.id)).map(([, name]) => name);
  let label = '';
  if (users.length === 1) label = `${users[0]} is typing…`;
  else if (users.length === 2) label = `${users[0]} and ${users[1]} are typing…`;
  else if (users.length > 2) label = 'Several people are typing…';
  indicator.textContent = label;
  indicator.classList.toggle('hidden', !label);
}

function updateAvailability(userId, available) {
  for (const conversation of state.conversations) {
    const member = conversation.members.find(item => item.id === userId);
    if (member) member.available = available;
  }
  renderConversations();
  const active = state.conversations.find(item => item.id === state.activeId);
  if (active) renderChatHeader(active);
}

function updateUserAvatar(userId) {
  state.avatarRevision++;
  if (Number(state.me?.id) === userId) {
    state.me.has_avatar = true;
    setAvatarPicture($('#profile-avatar'), `/api/avatars/users/${userId}`);
  }
  for (const conversation of state.conversations) {
    const member = conversation.members.find(item => Number(item.id) === userId);
    if (member) member.has_avatar = true;
  }
  for (const row of $$('.message-row')) {
    if (Number(row.dataset.senderId) === userId) {
      setAvatarPicture(row.querySelector('.message-avatar'), `/api/avatars/users/${userId}`);
    }
  }
  renderConversations();
  const active = state.conversations.find(item => item.id === state.activeId);
  if (active) renderChatHeader(active);
}

function clearAttachment() {
  SurfWorkspace.resetAttachment('main');
  state.file = null;
  $('#file-input').value = '';
  $('#attachment-chip').classList.add('hidden');
  $('#attachment-warning').classList.add('hidden');
}

async function uploadProfilePicture() {
  const input = $('#profile-avatar-input');
  const file = input.files[0];
  if (!file) return;
  if (file.size > 5 * 1024 * 1024) { toast('Profile pictures must be 5 MB or smaller.'); input.value = ''; return; }
  const form = new FormData(); form.append('file', file);
  try {
    await api('/api/me/avatar', { method: 'POST', body: form });
    updateUserAvatar(Number(state.me.id));
    await refreshConversations();
    toast('Profile picture updated.');
  } catch (error) { toast(error.message); }
  finally { input.value = ''; }
}

async function uploadConversationPicture() {
  const input = $('#conversation-avatar-input');
  const file = input.files[0];
  const conversationId = state.activeId;
  if (!file || !conversationId) return;
  if (file.size > 5 * 1024 * 1024) { toast('Conversation pictures must be 5 MB or smaller.'); input.value = ''; return; }
  const form = new FormData(); form.append('file', file);
  try {
    await api(`/api/conversations/${conversationId}/avatar`, { method: 'POST', body: form });
    state.avatarRevision++;
    await refreshConversations();
    renderDetails();
    toast('Conversation picture updated for its members.');
  } catch (error) { toast(error.message); }
  finally { input.value = ''; }
}

function closeModal() {
  SurfEmojis.close();
  state.lookupRequest++;
  $('#modal-backdrop').classList.add('hidden');
  $('#preview-content').replaceChildren();
  showError('#modal-error', '');
}

let userSearchTimer;
function emptyResult(text) { const element = document.createElement('div'); element.className = 'result-empty'; element.textContent = text; return element; }

function resultRow(name, subtitle, seed, action, handler) {
  const row = document.createElement('div'); row.className = 'result-row';
  row.append(avatar(name, seed, 'avatar result-avatar'));
  const copy = document.createElement('div'); copy.className = 'result-copy';
  const strong = document.createElement('strong'); strong.textContent = name;
  const small = document.createElement('small'); small.textContent = subtitle;
  copy.append(strong, small); row.append(copy);
  const button = document.createElement('button'); button.type = 'button'; button.className = 'small-action'; button.textContent = action; button.addEventListener('click', handler); row.append(button);
  return row;
}

async function createGroup(event) {
  event.preventDefault();
  const name = $('#group-name').value.trim();
  const invite_ids = [...state.groupInviteSelection.values()].map(user => user.user_id);
  const is_public = $('input[name="visibility"]:checked').value === 'public';
  try {
    const result = await api('/api/groups', { method: 'POST', body: { name, invite_ids, is_public,
      description: $('#group-description').value, announcement_only: $('#group-announcements').checked } });
    $('#group-form').reset();
    state.groupInviteSelection.clear();
    closeModal();
    await refreshConversations();
    await selectConversation(result.conversation.id);
    toast('Channel created. Say hello!');
  } catch (error) { showError('#modal-error', error.message); }
}

let publicSearchTimer;
async function searchPublicGroups() {
  const query = $('#group-search').value.trim();
  const results = $('#public-results');
  results.replaceChildren();
  try {
    const data = await api(`/api/groups/public?query=${encodeURIComponent(query)}`);
    if ($('#group-search').value.trim() !== query) return;
    if (!data.groups.length) { results.append(emptyResult('No public groups found yet.')); return; }
    for (const group of data.groups) {
      results.append(resultRow('#' + group.name, `${group.member_count} members · Entire team`, 'group:' + group.id,
        group.joined ? 'Open' : 'Join', async () => {
          try {
            if (!group.joined) await api(`/api/groups/${group.id}/join`, { method: 'POST' });
            closeModal();
            await refreshConversations();
            await selectConversation(group.id);
          } catch (error) { showError('#modal-error', error.message); }
        }));
    }
  } catch (error) { showError('#modal-error', error.message); }
}

async function loadPins() {
  const id = state.activeId;
  const request = ++state.lookupRequest;
  $('#pinned-results').replaceChildren(emptyResult('Loading pinned messages…'));
  try {
    const data = await api(`/api/conversations/${id}/pins`);
    if (request !== state.lookupRequest || state.activeId !== id) return;
    $('#pinned-results').replaceChildren();
    for (const message of data.messages) $('#pinned-results').append(messageResult(message));
    if (!data.messages.length) $('#pinned-results').append(emptyResult('No pinned messages yet. Use Pin on an important message.'));
  } catch (error) { if (request === state.lookupRequest) showError('#modal-error', error.message); }
}

async function jumpToMessage(messageId) {
  const id = state.activeId;
  let bubble = document.querySelector(`.message-bubble[data-message-id="${messageId}"]`);
  try {
    if (!bubble) {
      const data = await api(`/api/conversations/${id}/messages?around=${messageId}`);
      if (state.activeId !== id) return;
      state.historyMode = true;
      state.messageIds.clear(); state.messageData.clear(); state.oldestId = 0; state.latestId = 0;
      $('#message-list').replaceChildren();
      for (const message of data.messages) appendMessage(message);
      $('#latest-messages').classList.remove('hidden');
      $('#load-older').classList.remove('hidden');
      bubble = document.querySelector(`.message-bubble[data-message-id="${messageId}"]`);
    }
    closeModal();
    bubble?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    bubble?.classList.add('message-highlight');
    setTimeout(() => bubble?.classList.remove('message-highlight'), 2200);
  } catch (error) { toast(error.message); }
}

async function changeRole(member, role) {
  const id = state.activeId;
  if (role === 'owner' && !window.confirm(`Transfer ownership to ${member.username}? The current owner becomes an admin.`)) return;
  try {
    await api(`/api/groups/${id}/members/${member.id}`, { method: 'PATCH', body: { role } });
    await refreshConversations(); renderDetails();
  } catch (error) { showError('#modal-error', error.message); }
}

async function inviteMember(event) {
  event.preventDefault();
  const members = [...(state.inviteSelection?.values() || [])];
  if (!members.length) return;
  try {
    for (const member of members) await api(`/api/conversations/${state.activeId}/members`, { method: 'POST', body: { user_id: member.user_id } });
    state.inviteSelection.clear();
    await refreshConversations();
    renderDetails();
    toast('Invitation sent. They are now in the group.');
  } catch (error) { showError('#modal-error', error.message); }
}

function bindEvents() {
  $('#session-retry').addEventListener('click', resumeSiteSession);
  $('#profile-form').addEventListener('submit', saveProfile);
  $('#logout-button').addEventListener('click', async () => {
    try { await api('/api/auth/logout', { method: 'POST' }); } catch { /* clear local view anyway */ }
    showAuth();
  });
  $('#profile-avatar').addEventListener('click', () => $('#profile-avatar-input').click());
  $('#profile-avatar').addEventListener('keydown', event => {
    if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); $('#profile-avatar-input').click(); }
  });
  $('#profile-avatar-input').addEventListener('change', uploadProfilePicture);
  $('#conversation-avatar-input').addEventListener('change', uploadConversationPicture);
  $('#settings-button').addEventListener('click', openSettings);
  $('#settings-back').addEventListener('click', closeSettings);
  $('#settings-retry').addEventListener('click', refreshSettings);
  $('#anonymous-toggle').addEventListener('change', saveSettings);
  $('#theme-select').addEventListener('change', saveSettings);
  $('#enter-key-behavior').addEventListener('change', saveSettings);
  $$('.accent-options button').forEach(button => button.addEventListener('click', () => {
    state.settings.accent_color = button.dataset.accent;
    saveSettings();
  }));
  $('#copy-profile-link').addEventListener('click', async () => {
    try { await navigator.clipboard.writeText($('#profile-link-text').textContent); toast('Profile link copied.'); }
    catch { toast('Copy is unavailable in this browser.'); }
  });
  $('#new-dm-button').addEventListener('click', () => openModal('dm'));
  $('#empty-new-message').addEventListener('click', () => openModal('dm'));
  $('#new-group-button').addEventListener('click', () => openModal('group'));
  $('#explore-button').addEventListener('click', () => openModal('explore'));
  $('#details-button').addEventListener('click', () => openModal('details'));
  $('#search-messages-button').addEventListener('click', () => openModal('search'));
  $('#pins-button').addEventListener('click', () => openModal('pins'));
  $('#message-search-form').addEventListener('submit', event => { event.preventDefault(); searchMessages(); });
  $('#search-more').addEventListener('click', () => searchMessages(true));
  $('#latest-messages').addEventListener('click', () => selectConversation(state.activeId));
  $('#back-button').addEventListener('click', () => $('#app-shell').classList.remove('show-chat'));
  $('#conversation-search').addEventListener('input', renderConversations);
  $$('.conversation-tab').forEach(button => button.addEventListener('click', () => {
    state.filter = button.dataset.filter;
    $$('.conversation-tab').forEach(tab => tab.classList.toggle('active', tab === button));
    renderConversations();
  }));
  $('#message-form').addEventListener('submit', sendMessage);
  $('#message-list').addEventListener('click', onMessageAction);
  $('#message-input').addEventListener('input', handleTypingInput);
  $('#message-input').addEventListener('blur', () => { clearTimeout(state.typingTimeout); sendTyping(false); });
  $('#message-input').addEventListener('keydown', handleComposerKeydown);
  $('#load-older').addEventListener('click', loadOlder);
  $$('.format-button').forEach(button => button.addEventListener('click', () => wrapSelection(button.dataset.style)));
  $('#link-button').addEventListener('click', () => openModal('link'));
  $('#link-form').addEventListener('submit', addLink);
  $('#file-button').addEventListener('click', () => $('#file-input').click());
  $('#file-input').addEventListener('change', () => {
    const file = $('#file-input').files[0];
    if (!file) return;
    if (!validateAttachment(file)) { clearAttachment(); SurfWorkspace.saveDraft('main'); return; }
    state.file = file;
    $('#attachment-name').textContent = `${file.name} · ${formatSize(file.size)}`;
    $('#attachment-chip').classList.remove('hidden');
    renderAttachmentWarning('main', file);
    SurfWorkspace.saveDraft('main');
  });
  $('#remove-attachment').addEventListener('click', () => { clearAttachment(); SurfWorkspace.saveDraft('main'); });
  $('#modal-close').addEventListener('click', closeModal);
  $('#modal-backdrop').addEventListener('click', event => { if (event.target === $('#modal-backdrop')) closeModal(); });
  document.addEventListener('keydown', event => { if (event.key === 'Escape') { if (SurfEmojis.isOpen) { event.preventDefault(); SurfEmojis.close(true); } else closeModal(); } });
  $('#user-search').addEventListener('input', () => { clearTimeout(userSearchTimer); userSearchTimer = setTimeout(searchUsers, 240); });
  $('#group-form').addEventListener('submit', createGroup);
  $('#group-search').addEventListener('input', () => { clearTimeout(publicSearchTimer); publicSearchTimer = setTimeout(searchPublicGroups, 240); });
  $('#invite-form').addEventListener('submit', inviteMember);
}

