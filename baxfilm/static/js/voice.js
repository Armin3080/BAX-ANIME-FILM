/* BOZFILM voice chat - real WebRTC audio between browsers.
 *
 * Signalling runs over Socket.IO (server only relays SDP and ICE). Each pair of participants
 * builds one RTCPeerConnection using the "perfect negotiation" pattern:
 *   - the polite peer (lower socket id) rolls back on offer collisions,
 *   - the impolite peer ignores colliding offers,
 *   - ICE candidates are buffered safely and ICE restarts recover from network changes.
 * Audio is never recorded or routed through the server.
 */
(function () {
  'use strict';

  const BOZ = (window.BOZ = window.BOZ || {});

  BOZ.voice = {
    init: function (socket, cfg) {
      const joinBtn = document.getElementById('btnVoiceJoin');
      if (!joinBtn) return null;
      const leaveBtn = document.getElementById('btnVoiceLeave');
      const micBtn = document.getElementById('btnMic');
      const deafenBtn = document.getElementById('btnDeafen');
      const stateEl = document.getElementById('voiceState');
      const listEl = document.getElementById('voiceList');
      const audioHolder = document.getElementById('voiceAudio');
      const canvas = document.getElementById('voiceCanvas');
      const dot = document.getElementById('voiceDot');
      const ctx2d = canvas ? canvas.getContext('2d') : null;

      let mySid = null;
      let wantVoice = false;
      let joined = false;
      let localStream = null;
      let muted = false;
      let deafened = false;
      let audioCtx = null;
      let localAnalyser = null;
      let rafId = null;
      let iceConfig = null;
      let myLevel = 0;
      const members = new Map(); // sid -> {sid, user_id, username, avatar, muted}
      const peers = new Map(); // sid -> peer state
      const levels = new Map(); // sid -> smoothed level
      const history = new Array(64).fill(0);
      const timeBuf = new Uint8Array(256);

      /* ------------------------------------------------------------ UI */
      function setState(key, label) {
        if (!stateEl) return;
        stateEl.setAttribute('data-state', key);
        if (key !== 'error') stateEl.removeAttribute('data-reason');
        stateEl.textContent = label;
      }

      function updateButtons() {
        joinBtn.hidden = wantVoice;
        if (leaveBtn) leaveBtn.hidden = !wantVoice;
        if (micBtn) {
          micBtn.hidden = !wantVoice;
          micBtn.textContent = BOZ.t(muted ? 'js.voice.unmute' : 'js.voice.mute');
          micBtn.setAttribute('aria-pressed', String(muted));
        }
        if (deafenBtn) {
          deafenBtn.hidden = !wantVoice;
          deafenBtn.textContent = BOZ.t(deafened ? 'js.voice.undeafen' : 'js.voice.deafen');
          deafenBtn.setAttribute('aria-pressed', String(deafened));
        }
        if (dot) dot.classList.toggle('is-live', wantVoice);
      }

      function statusText(member, connection) {
        if (member.self) {
          if (!wantVoice) return BOZ.t('js.voice.idle');
          return BOZ.t(muted ? 'js.voice.muted' : 'js.voice.live');
        }
        if (member.muted) return BOZ.t('js.voice.muted');
        const map = {
          connected: 'js.voice.connected',
          connecting: 'js.voice.connecting',
          reconnecting: 'js.voice.reconnecting',
          failed: 'js.voice.failed',
          disconnected: 'js.voice.disconnected',
        };
        return BOZ.t(map[connection] || 'js.voice.waiting');
      }

      function renderMember(member) {
        const peer = member.self ? null : peers.get(member.sid);
        const connection = peer ? peer.state : 'waiting';
        const classes = 'voice-item' + (member.muted ? ' is-muted' : '');
        const bars = [];
        for (let i = 0; i < 5; i++) bars.push(BOZ.el('i'));
        const wave = BOZ.el('div', { class: 'wave', 'data-wave': member.sid, 'aria-hidden': 'true' }, bars);
        const name = member.self ? member.username + ' · ' + BOZ.t('js.voice.you') : member.username;
        const item = BOZ.el('li', { class: classes, 'data-sid': member.sid }, [
          BOZ.el('img', { src: member.avatar || cfg.defaultAvatar, alt: '' }),
          BOZ.el('div', { class: 'voice-meta' }, [
            BOZ.el('span', { class: 'person-name', text: name }),
            BOZ.el('span', { class: 'voice-status', text: statusText(member, connection) }),
          ]),
          wave,
        ]);
        if (!member.self) {
          const volume = BOZ.el('input', { type: 'range', min: '0', max: '1', step: '0.05', value: String(peer ? peer.volume : 1), 'aria-label': BOZ.t('js.voice.volume') });
          volume.addEventListener('input', function () {
            const target = peers.get(member.sid);
            if (!target) return;
            target.volume = parseFloat(volume.value);
            if (target.audio) target.audio.volume = target.volume;
          });
          item.appendChild(BOZ.el('label', { class: 'voice-vol' }, [BOZ.el('span', { text: BOZ.t('js.voice.volume') }), volume]));
        }
        return item;
      }

      function renderList() {
        if (!listEl) return;
        listEl.textContent = '';
        const entries = [];
        if (wantVoice) {
          entries.push({ sid: mySid, self: true, user_id: cfg.userId, username: cfg.username, avatar: cfg.avatar, muted: muted });
        }
        members.forEach(function (member) {
          if (member.sid !== mySid) entries.push(member);
        });
        if (!entries.length) {
          listEl.appendChild(BOZ.el('li', { class: 'muted small', text: BOZ.t('js.voice.none') }));
          return;
        }
        entries.forEach(function (member) { listEl.appendChild(renderMember(member)); });
      }

      /* ------------------------------------------------------------ audio analysis */
      function ensureAudioContext() {
        if (!audioCtx) {
          const Ctx = window.AudioContext || window.webkitAudioContext;
          if (!Ctx) return null;
          audioCtx = new Ctx();
        }
        if (audioCtx.state === 'suspended') audioCtx.resume().catch(function () {});
        return audioCtx;
      }

      function makeAnalyser(stream) {
        const ctx = ensureAudioContext();
        if (!ctx || !stream) return null;
        try {
          const source = ctx.createMediaStreamSource(stream);
          const analyser = ctx.createAnalyser();
          analyser.fftSize = 256;
          analyser.smoothingTimeConstant = 0.6;
          source.connect(analyser); // analysis only: never connected to the speakers
          return analyser;
        } catch (err) {
          return null;
        }
      }

      function measure(analyser) {
        if (!analyser) return 0;
        analyser.getByteTimeDomainData(timeBuf);
        let sum = 0;
        for (let i = 0; i < timeBuf.length; i++) {
          const v = (timeBuf[i] - 128) / 128;
          sum += v * v;
        }
        return Math.min(1, Math.sqrt(sum / timeBuf.length) * 3.2);
      }

      function smooth(previous, next) {
        return next > previous ? previous * 0.3 + next * 0.7 : previous * 0.85 + next * 0.15;
      }

      function updateWave(sid, level) {
        if (!listEl || !sid) return;
        const wave = listEl.querySelector('[data-wave="' + sid + '"]');
        if (!wave) return;
        const row = wave.parentElement;
        const speaking = level > 0.06 && !(sid === mySid && muted);
        row.classList.toggle('is-speaking', speaking);
        const t = performance.now() / 160;
        for (let i = 0; i < wave.children.length; i++) {
          const pulse = 0.5 + Math.abs(Math.sin(t + i * 1.7)) * 0.7;
          const height = 4 + Math.round(level * 18 * pulse);
          wave.children[i].style.height = Math.min(22, height) + 'px';
        }
      }

      function drawCanvas() {
        if (!ctx2d || !canvas) return;
        let loudest = myLevel;
        levels.forEach(function (value) { if (value > loudest) loudest = value; });
        history.push(loudest);
        history.shift();
        const w = canvas.width;
        const h = canvas.height;
        ctx2d.clearRect(0, 0, w, h);
        const gradient = ctx2d.createLinearGradient(0, 0, w, 0);
        gradient.addColorStop(0, '#22d3ee');
        gradient.addColorStop(1, '#8b5cf6');
        ctx2d.fillStyle = gradient;
        const barWidth = w / history.length;
        for (let i = 0; i < history.length; i++) {
          const barHeight = Math.max(2, history[i] * h * 0.9);
          ctx2d.fillRect(i * barWidth + 1, (h - barHeight) / 2, Math.max(1, barWidth - 2), barHeight);
        }
      }

      function loop() {
        rafId = requestAnimationFrame(loop);
        myLevel = smooth(myLevel, muted ? 0 : measure(localAnalyser));
        updateWave(mySid, myLevel);
        peers.forEach(function (peer, sid) {
          const next = smooth(levels.get(sid) || 0, measure(peer.analyser));
          levels.set(sid, next);
          updateWave(sid, next);
        });
        drawCanvas();
      }

      function startLoop() {
        if (rafId === null) rafId = requestAnimationFrame(loop);
      }

      function stopLoop() {
        if (rafId !== null) cancelAnimationFrame(rafId);
        rafId = null;
        if (ctx2d && canvas) ctx2d.clearRect(0, 0, canvas.width, canvas.height);
        history.fill(0);
      }

      /* ------------------------------------------------------------ peers */
      async function loadIce() {
        if (iceConfig) return iceConfig;
        try {
          const response = await fetch(cfg.iceUrl, { credentials: 'same-origin' });
          const data = await response.json();
          iceConfig = { iceServers: data.iceServers || [] };
        } catch (err) {
          iceConfig = { iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] };
        }
        return iceConfig;
      }

      function attachRemote(peer, stream) {
        if (!audioHolder) return;
        if (!peer.audio) {
          const el = document.createElement('audio');
          el.autoplay = true;
          el.playsInline = true;
          el.setAttribute('data-peer', peer.sid);
          audioHolder.appendChild(el);
          peer.audio = el;
        }
        peer.audio.srcObject = stream;
        peer.audio.volume = peer.volume;
        peer.audio.muted = deafened;
        const playing = peer.audio.play();
        if (playing && playing.catch) playing.catch(function () {});
        peer.analyser = makeAnalyser(stream);
      }

      function restartIce(peer) {
        try {
          if (peer.pc.restartIce) peer.pc.restartIce();
        } catch (err) {
          /* connection already closed */
        }
      }

      function createPeer(sid) {
        if (peers.has(sid)) return peers.get(sid);
        const pc = new RTCPeerConnection(iceConfig || { iceServers: [] });
        const peer = {
          sid: sid,
          pc: pc,
          polite: mySid < sid,
          makingOffer: false,
          ignoreOffer: false,
          pendingAnswer: false,
          audio: null,
          analyser: null,
          state: 'connecting',
          volume: 1,
          disconnectTimer: null,
        };
        peers.set(sid, peer);

        if (localStream) {
          localStream.getTracks().forEach(function (track) { pc.addTrack(track, localStream); });
        }

        pc.onnegotiationneeded = async function () {
          try {
            peer.makingOffer = true;
            await pc.setLocalDescription();
            socket.emit('voice_signal', { to: sid, kind: 'description', payload: pc.localDescription });
          } catch (err) {
            console.warn('BOZFILM voice: negotiation failed', err);
          } finally {
            peer.makingOffer = false;
          }
        };

        pc.onicecandidate = function (event) {
          if (event.candidate) {
            socket.emit('voice_signal', { to: sid, kind: 'candidate', payload: event.candidate.toJSON() });
          }
        };

        pc.ontrack = function (event) {
          const stream = event.streams && event.streams[0] ? event.streams[0] : new MediaStream([event.track]);
          attachRemote(peer, stream);
        };

        pc.onconnectionstatechange = function () {
          const s = pc.connectionState;
          clearTimeout(peer.disconnectTimer);
          if (s === 'connected') {
            peer.state = 'connected';
          } else if (s === 'connecting' || s === 'new') {
            peer.state = 'connecting';
          } else if (s === 'disconnected') {
            peer.state = 'reconnecting';
            peer.disconnectTimer = setTimeout(function () {
              if (pc.connectionState === 'disconnected') restartIce(peer);
            }, 3000);
          } else if (s === 'failed') {
            peer.state = 'failed';
            restartIce(peer);
          } else if (s === 'closed') {
            peer.state = 'disconnected';
          }
          renderList();
        };

        return peer;
      }

      function closePeer(peer, removeFromMap) {
        clearTimeout(peer.disconnectTimer);
        const pc = peer.pc;
        pc.onnegotiationneeded = null;
        pc.onicecandidate = null;
        pc.ontrack = null;
        pc.onconnectionstatechange = null;
        try { pc.close(); } catch (err) { /* already closed */ }
        if (peer.audio) {
          peer.audio.srcObject = null;
          peer.audio.remove();
          peer.audio = null;
        }
        peer.analyser = null;
        if (removeFromMap) {
          peers.delete(peer.sid);
          levels.delete(peer.sid);
        }
      }

      function closeAllPeers() {
        peers.forEach(function (peer) { closePeer(peer, false); });
        peers.clear();
        levels.clear();
      }

      async function handleSignal(message) {
        if (!wantVoice || !localStream) return;
        const from = message.from;
        let peer = peers.get(from);
        if (!peer) {
          if (!mySid) return;
          peer = createPeer(from);
        }
        const pc = peer.pc;
        try {
          if (message.kind === 'description') {
            const description = message.payload;
            const readyForOffer = !peer.makingOffer && (pc.signalingState === 'stable' || peer.pendingAnswer);
            const offerCollision = description.type === 'offer' && !readyForOffer;
            peer.ignoreOffer = !peer.polite && offerCollision;
            if (peer.ignoreOffer) return;
            peer.pendingAnswer = description.type === 'answer';
            await pc.setRemoteDescription(description);
            peer.pendingAnswer = false;
            if (description.type === 'offer') {
              await pc.setLocalDescription();
              socket.emit('voice_signal', { to: from, kind: 'description', payload: pc.localDescription });
            }
          } else if (message.kind === 'candidate') {
            try {
              await pc.addIceCandidate(message.payload);
            } catch (err) {
              if (!peer.ignoreOffer) console.warn('BOZFILM voice: ICE candidate rejected', err);
            }
          }
        } catch (err) {
          console.warn('BOZFILM voice: signalling error', err);
        }
      }

      /* ------------------------------------------------------------ actions */
      function applyMute() {
        if (!localStream) return;
        localStream.getAudioTracks().forEach(function (track) { track.enabled = !muted; });
      }

      function toggleMute() {
        if (!wantVoice) return;
        muted = !muted;
        applyMute();
        socket.emit('voice_state', { muted: muted });
        updateButtons();
        renderList();
      }

      function toggleDeafen() {
        if (!wantVoice) return;
        deafened = !deafened;
        if (audioHolder) {
          audioHolder.querySelectorAll('audio').forEach(function (el) { el.muted = deafened; });
        }
        updateButtons();
      }

      async function join() {
        if (wantVoice) return;
        if (!window.RTCPeerConnection) {
          BOZ.toast(BOZ.t('js.voice.unsupported'), 'error');
          return;
        }
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
          BOZ.toast(BOZ.t('js.voice.insecure'), 'error');
          setState('error', BOZ.t('js.voice.error'));
          return;
        }
        joinBtn.disabled = true;
        setState('connecting', BOZ.t('js.voice.connecting'));
        try {
          localStream = await navigator.mediaDevices.getUserMedia({
            audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
            video: false,
          });
        } catch (err) {
          joinBtn.disabled = false;
          const device = err && err.name === 'NotFoundError';
          const key = device ? 'js.voice.no_device' : 'js.voice.permission_denied';
          BOZ.toast(BOZ.t(key), 'error');
          setState('error', BOZ.t('js.voice.error'));
          const reasonEl = document.getElementById('voiceState');
          if (reasonEl) reasonEl.setAttribute('data-reason', device ? 'device' : 'permission');
          return;
        }
        await loadIce();
        ensureAudioContext();
        localAnalyser = makeAnalyser(localStream);
        wantVoice = true;
        muted = false;
        deafened = false;
        applyMute();
        joinBtn.disabled = false;
        startLoop();
        socket.emit('voice_join');
        setState('connecting', BOZ.t('js.voice.waiting'));
        updateButtons();
        renderList();
        BOZ.toast(BOZ.t('js.voice.joined'), 'success');
      }

      function leave(silent) {
        if (!wantVoice) return;
        wantVoice = false;
        joined = false;
        socket.emit('voice_leave');
        closeAllPeers();
        members.forEach(function (member) { member.muted = false; });
        if (localStream) {
          localStream.getTracks().forEach(function (track) { track.stop(); });
          localStream = null;
        }
        localAnalyser = null;
        stopLoop();
        if (audioCtx) {
          audioCtx.close().catch(function () {});
          audioCtx = null;
        }
        if (audioHolder) audioHolder.textContent = '';
        muted = false;
        deafened = false;
        myLevel = 0;
        setState('idle', BOZ.t('js.voice.idle'));
        updateButtons();
        renderList();
        if (!silent) BOZ.toast(BOZ.t('js.voice.left'), 'info');
      }

      /* ------------------------------------------------------------ socket */
      socket.on('room_state', function (state) {
        mySid = state.sid || mySid;
        members.clear();
        (state.voice || []).forEach(function (member) {
          if (member.sid !== mySid) members.set(member.sid, member);
        });
        renderList();
      });

      socket.on('voice_peers', function (payload) {
        if (!wantVoice) return;
        mySid = payload.self;
        closeAllPeers();
        members.clear();
        (payload.peers || []).forEach(function (member) { members.set(member.sid, member); });
        (payload.peers || []).forEach(function (member) { createPeer(member.sid); });
        joined = true;
        setState('connected', BOZ.t(members.size ? 'js.voice.count' : 'js.voice.waiting', members.size));
        renderList();
      });

      socket.on('voice_peer_joined', function (payload) {
        const peer = payload.peer;
        if (!peer || peer.sid === mySid) return;
        members.set(peer.sid, peer);
        if (wantVoice && joined && !peers.has(peer.sid)) createPeer(peer.sid);
        renderList();
      });

      socket.on('voice_peer_left', function (payload) {
        members.delete(payload.sid);
        const peer = peers.get(payload.sid);
        if (peer) closePeer(peer, true);
        renderList();
      });

      socket.on('voice_state', function (payload) {
        const member = members.get(payload.sid);
        if (member) member.muted = !!payload.muted;
        renderList();
      });

      socket.on('voice_signal', function (message) {
        handleSignal(message);
      });

      socket.on('room_error', function (payload) {
        if (payload && payload.key === 'err.rate_limited' && wantVoice) {
          BOZ.toast(BOZ.t(payload.key), 'error');
        }
      });

      /* ------------------------------------------------------------ buttons */
      joinBtn.addEventListener('click', join);
      if (leaveBtn) leaveBtn.addEventListener('click', function () { leave(false); });
      if (micBtn) micBtn.addEventListener('click', toggleMute);
      if (deafenBtn) deafenBtn.addEventListener('click', toggleDeafen);
      window.addEventListener('beforeunload', function () {
        if (wantVoice) socket.emit('voice_leave');
      });

      updateButtons();
      renderList();

      return {
        // Called after every (re)connect and room_join: rebuild voice presence cleanly.
        resume: function () {
          if (!wantVoice) return;
          closeAllPeers();
          members.clear();
          joined = false;
          setState('connecting', BOZ.t('js.voice.reconnecting'));
          socket.emit('voice_join');
        },
        // Called on disconnect: keep the local microphone but mark the state.
        onDisconnect: function () {
          if (!wantVoice) return;
          setState('reconnecting', BOZ.t('js.voice.reconnecting'));
        },
      };
    },
  };
})();
