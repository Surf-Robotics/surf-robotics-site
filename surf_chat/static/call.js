(() => {
  const peers = new Map();
  const remoteStreams = new Map();
  const queuedIce = new Map();
  const sharedStreams = new Set();
  let call = null;
  let localStream = null;
  let pendingInvite = null;
  let durationTimer = null;
  let startedAt = 0;

  const send = (type, extra = {}) => {
    if (state.socket?.readyState !== WebSocket.OPEN) { toast('Reconnecting to chat. Please try again in a moment.'); return; }
    state.socket.send(JSON.stringify({type, conversation_id:call?.conversationId || pendingInvite?.conversation_id,
      call_id:call?.id || pendingInvite?.call_id, ...extra}));
  };
  const setStatus = text => { $('#call-status').textContent = text; };
  const renderLocal = () => {
    let tile = $('#call-tiles').querySelector('[data-tile="local"]');
    if (!tile) { tile = makeTile('local', `${state.me?.username || 'You'} (you)`); $('#call-tiles').prepend(tile); }
    tile.querySelector('video').srcObject = localStream;
  };
  function makeTile(id, label) {
    const tile = document.createElement('div'); tile.className = 'call-tile'; tile.dataset.tile = id;
    const video = document.createElement('video'); video.autoplay = true; video.playsInline = true; video.muted = id === 'local';
    const name = document.createElement('span'); name.className = 'call-tile-name'; name.textContent = label;
    tile.append(video, name); return tile;
  }
  function showPanel() {
    $('#call-panel').classList.remove('hidden'); $('#call-invite').classList.add('hidden');
    $('#call-title').textContent = activeConversation() ? `${conversationName(activeConversation())} meeting` : 'Surf Chat meeting';
    $('#call-start').classList.add('hidden');
  }
  function updateShareControls() {
    $('#call-share').classList.toggle('hidden', sharedStreams.size > 0);
    $('#call-add-share').classList.toggle('hidden', sharedStreams.size === 0);
    const canCrop = typeof CropTarget !== 'undefined' && [...sharedStreams].some(stream =>
      stream.getVideoTracks().some(track => track.cropTo && track.getSettings().displaySurface === 'browser'));
    $('#call-region').classList.toggle('hidden', !canCrop);
  }
  function rtc(peerId) {
    const key = String(peerId);
    if (peers.has(key)) return peers.get(key);
    const pc = new RTCPeerConnection({iceServers:[{urls:'stun:stun.l.google.com:19302'}]});
    peers.set(key, pc);
    for (const track of localStream?.getTracks() || []) pc.addTrack(track, localStream);
    for (const source of sharedStreams) for (const track of source.getTracks()) pc.addTrack(track, source);
    pc.onicecandidate = event => { if (event.candidate) send('call_signal', {target_id:Number(peerId), signal:{candidate:event.candidate}}); };
    pc.onnegotiationneeded = async () => {
      if (pc.signalingState !== 'stable') return;
      try {
        const offer = await pc.createOffer();
        if (pc.signalingState !== 'stable') return;
        await pc.setLocalDescription(offer);
        send('call_signal', {target_id:Number(peerId), signal:{description:pc.localDescription}});
      } catch { /* A peer may have left while new media was being added. */ }
    };
    pc.ontrack = event => {
      const stream = event.streams[0] || new MediaStream([event.track]);
      const streamKey = `${key}:${stream.id}`;
      if (remoteStreams.has(streamKey)) return;
      remoteStreams.set(streamKey, stream);
      const member = activeConversation()?.members?.find(item => Number(item.id) === Number(peerId));
      const earlierStreams = [...remoteStreams.keys()].filter(item => item.startsWith(`${key}:`)).length > 1;
      const label = `${member?.username || 'Teammate'}${earlierStreams ? ' · shared screen' : ''}`;
      const tile = makeTile(`peer-${key}-${stream.id}`, label); tile.dataset.peerId = key;
      tile.querySelector('video').srcObject = stream; $('#call-tiles').append(tile);
    };
    pc.onconnectionstatechange = () => {
      if (pc.connectionState === 'failed') setStatus('Connection trouble. Check your network and try again.');
      if (pc.connectionState === 'connected') setStatus(`Connected · ${peers.size + 1} participants`);
    };
    return pc;
  }
  async function offerTo(userId) {
    const pc = rtc(userId);
    const offer = await pc.createOffer(); await pc.setLocalDescription(offer);
    send('call_signal', {target_id:Number(userId), signal:{description:pc.localDescription}});
  }
  async function beginLocalMedia() {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('Camera and microphone require a secure connection (HTTPS) and a supported browser.');
    try { localStream = await navigator.mediaDevices.getUserMedia({audio:true, video:{width:{ideal:1280},height:{ideal:720}}}); }
    catch (error) {
      if (error.name === 'NotAllowedError' || error.name === 'NotFoundError') {
        try { localStream = await navigator.mediaDevices.getUserMedia({audio:true, video:false}); toast('Camera unavailable; joining with microphone only.'); }
        catch { throw new Error('Allow microphone access in your browser to join the meeting.'); }
      } else throw error;
    }
    renderLocal();
  }
  async function startCall() {
    const conversation = activeConversation(); if (!conversation) return;
    if (state.socket?.readyState !== WebSocket.OPEN) { toast('Connecting to chat. Try again in a moment.'); return; }
    try {
      call = {id:crypto.randomUUID(), conversationId:conversation.id};
      await beginLocalMedia(); showPanel(); setStatus('Calling conversation…'); startedAt = Date.now();
      $('#call-title').textContent = `${conversationName(conversation)} meeting`;
      send('call_invite');
      durationTimer = setInterval(() => { if (call) setStatus(`Meeting in progress · ${Math.floor((Date.now()-startedAt)/60000)}:${String(Math.floor((Date.now()-startedAt)/1000)%60).padStart(2,'0')}`); },1000);
    } catch (error) { await cleanup(false); toast(error.message || 'Could not start the call.'); }
  }
  async function acceptInvite() {
    const invite = pendingInvite; if (!invite) return;
    call = {id:invite.call_id, conversationId:invite.conversation_id};
    try {
      await beginLocalMedia(); showPanel(); setStatus('Joining meeting…'); startedAt = Date.now();
      send('call_join'); durationTimer = setInterval(() => { if (call) setStatus(`Meeting in progress · ${Math.floor((Date.now()-startedAt)/60000)}:${String(Math.floor((Date.now()-startedAt)/1000)%60).padStart(2,'0')}`); },1000);
    } catch (error) { call = null; toast(error.message || 'Could not join the call.'); }
    pendingInvite = null;
  }
  async function shareScreen() {
    if (!navigator.mediaDevices?.getDisplayMedia) { toast('Screen sharing is not supported in this browser.'); return; }
    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({video:{frameRate:{ideal:15,max:30}},audio:true,
        preferCurrentTab:true, selfBrowserSurface:'include', surfaceSwitching:'include', systemAudio:'include'});
      sharedStreams.add(stream); updateShareControls();
      const tile = makeTile(`share-${sharedStreams.size}`, 'Your shared screen'); tile.querySelector('video').srcObject = stream; $('#call-tiles').append(tile);
      for (const pc of peers.values()) for (const track of stream.getTracks()) pc.addTrack(track, stream);
      const videoTrack = stream.getVideoTracks()[0];
      videoTrack?.addEventListener('ended', () => {
        sharedStreams.delete(stream); tile.remove(); updateShareControls();
        for (const pc of peers.values()) for (const sender of pc.getSenders()) if (stream.getTracks().includes(sender.track)) pc.removeTrack(sender);
      }, {once:true});
    } catch (error) { if (error.name !== 'NotAllowedError') toast(error.message || 'Could not share the screen.'); }
  }
  async function chooseRegion() {
    const source = [...sharedStreams].find(stream => stream.getVideoTracks().some(track => track.cropTo && track.getSettings().displaySurface === 'browser'));
    const track = source?.getVideoTracks()[0];
    if (!track || typeof CropTarget === 'undefined') return;
    const picker = document.createElement('div'); picker.className = 'call-region-picker'; picker.setAttribute('role','application');
    const hint = document.createElement('span'); hint.textContent = 'Drag to select the area to share · Esc to cancel'; picker.append(hint);
    const area = document.createElement('div'); area.className = 'call-region-box'; picker.append(area); document.body.append(picker);
    let origin = null;
    const finish = async () => {
      document.removeEventListener('keydown', cancel);
      if (!origin) { picker.remove(); return; }
      try {
        const target = await CropTarget.fromElement(area);
        area.classList.add('call-region-target'); document.body.append(area); picker.remove();
        await track.cropTo(target); setStatus('Sharing a selected region');
      }
      catch { picker.remove(); toast('This browser could not crop that screen share. Choose the tab in the screen picker and try again.'); }
    };
    const cancel = event => { if (event.key === 'Escape') { origin = null; picker.remove(); document.removeEventListener('keydown', cancel); } };
    document.addEventListener('keydown', cancel);
    picker.addEventListener('pointerdown', event => {
      if (event.target === hint) return;
      origin = {x:event.clientX,y:event.clientY}; area.style.cssText = `left:${origin.x}px;top:${origin.y}px;width:1px;height:1px;opacity:.9`;
      picker.setPointerCapture(event.pointerId);
    });
    picker.addEventListener('pointermove', event => {
      if (!origin) return;
      const left = Math.min(origin.x,event.clientX), top = Math.min(origin.y,event.clientY);
      area.style.left = `${left}px`; area.style.top = `${top}px`;
      area.style.width = `${Math.max(1,Math.abs(event.clientX-origin.x))}px`; area.style.height = `${Math.max(1,Math.abs(event.clientY-origin.y))}px`;
    });
    picker.addEventListener('pointerup', finish, {once:true});
  }
  async function cleanup(notify = true) {
    const old = call;
    call = null; clearInterval(durationTimer); durationTimer = null;
    if (notify && old) send('call_leave', {call_id:old.id, conversation_id:old.conversationId});
    for (const pc of peers.values()) pc.close(); peers.clear(); remoteStreams.clear(); queuedIce.clear();
    for (const stream of sharedStreams) stream.getTracks().forEach(track => track.stop()); sharedStreams.clear();
    $$('.call-region-target').forEach(target => target.remove());
    localStream?.getTracks().forEach(track => track.stop()); localStream = null;
    $('#call-tiles').replaceChildren(); $('#call-panel').classList.add('hidden'); $('#call-invite').classList.add('hidden');
    $('#call-start').classList.toggle('hidden', !activeConversation()); updateShareControls();
    if (state.socket?.readyState === WebSocket.OPEN && old && notify) setStatus('Call ended');
  }
  async function handle(payload) {
    if (payload.type === 'call_invite') {
      if (call) {
        if (state.socket?.readyState === WebSocket.OPEN) state.socket.send(JSON.stringify({type:'call_decline', conversation_id:payload.conversation_id, call_id:payload.call_id}));
        return;
      }
      pendingInvite = payload;
      $('#call-invite-title').textContent = `Call from ${payload.from_name || 'a teammate'}`;
      $('#call-invite').classList.remove('hidden'); return;
    }
    if (!call || payload.call_id !== call.id || payload.conversation_id !== call.conversationId) return;
    if (payload.type === 'call_decline') { setStatus(`${payload.from_name || 'A teammate'} declined`); return; }
    if (payload.type === 'call_leave') {
      peers.get(String(payload.from_id))?.close(); peers.delete(String(payload.from_id));
      for (const key of remoteStreams.keys()) if (key.startsWith(`${payload.from_id}:`)) remoteStreams.delete(key);
      $$(`[data-peer-id="${payload.from_id}"]`).forEach(tile => tile.remove());
      if (!peers.size) setStatus('Waiting for teammates…'); return;
    }
    if (payload.type === 'call_join') { await offerTo(payload.from_id); return; }
    if (payload.type !== 'call_signal') return;
    const pc = rtc(payload.from_id), signal = payload.signal || {};
    if (signal.description) {
      await pc.setRemoteDescription(signal.description);
      for (const candidate of queuedIce.get(String(payload.from_id)) || []) { try { await pc.addIceCandidate(candidate); } catch {} }
      queuedIce.delete(String(payload.from_id));
      if (signal.description.type === 'offer') {
        const answer = await pc.createAnswer(); await pc.setLocalDescription(answer);
        send('call_signal', {target_id:payload.from_id, signal:{description:pc.localDescription}});
      }
    } else if (signal.candidate) {
      if (!pc.remoteDescription) queuedIce.set(String(payload.from_id), [...(queuedIce.get(String(payload.from_id)) || []), signal.candidate]);
      else { try { await pc.addIceCandidate(signal.candidate); } catch {} }
    }
  }
  window.SurfCalls = {handle, cleanup, get active() { return Boolean(call); }};
  $('#call-start').addEventListener('click', startCall);
  $('#call-accept').addEventListener('click', acceptInvite);
  $('#call-decline').addEventListener('click', () => { if (pendingInvite) send('call_decline', {conversation_id:pendingInvite.conversation_id, call_id:pendingInvite.call_id}); pendingInvite = null; $('#call-invite').classList.add('hidden'); });
  $('#call-end').addEventListener('click', () => cleanup(true));
  $('#call-close').addEventListener('click', () => cleanup(true));
  $('#call-mic').addEventListener('click', () => { const track = localStream?.getAudioTracks()[0]; if (!track) return; track.enabled = !track.enabled; $('#call-mic').textContent = track.enabled ? '🎙 Mute mic' : '🔇 Unmute mic'; $('#call-mic').setAttribute('aria-pressed', String(track.enabled)); });
  $('#call-camera').addEventListener('click', () => { const track = localStream?.getVideoTracks()[0]; if (!track) return; track.enabled = !track.enabled; $('#call-camera').textContent = track.enabled ? '📷 Turn camera off' : '📷 Turn camera on'; $('#call-camera').setAttribute('aria-pressed', String(track.enabled)); });
  $('#call-share').addEventListener('click', shareScreen); $('#call-add-share').addEventListener('click', shareScreen); $('#call-region').addEventListener('click', chooseRegion);
  window.addEventListener('beforeunload', () => { if (call && state.socket?.readyState === WebSocket.OPEN) send('call_leave'); });
})();
