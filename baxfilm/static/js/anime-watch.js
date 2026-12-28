(function () {
  'use strict';
  const root = document.getElementById('watchRoot');
  if (!root) return;
  const el = function (id) { return document.getElementById(id); };
  const frame = el('animeFrame'), shell = el('animePlayer'), overlay = el('subtitleOverlay'), track = el('subtitleTrack');
  const loading = el('animeOverlay'), error = el('animeErrorBox'), status = el('subtitleStatus');
  const audio = el('audioSel'), panel = el('subPanel'), aaBtn = el('subSettingsBtn');
  const trackSel = el('subTrackSel'), syncBadge = el('syncBadge');
  const id = Number(root.dataset.anilistId);

  /* ----- playback state (unchanged behaviour: episodes, embed, prev/next, retry) ----- */
  let episodes = [], current = null, clock = null, request = 0, lastSignal = 0;

  /* ----- subtitle model ----- */
  const MAX_TRACKS = 6;
  const FONTS = {
    system: 'system-ui, -apple-system, "Segoe UI", Tahoma, sans-serif',
    serif: 'Georgia, "Times New Roman", serif',
    mono: '"Courier New", Consolas, monospace',
    humanist: '"Trebuchet MS", Verdana, sans-serif'
  };
  const PRESETS = {
    default: { font: 'system', size: 22, weight: 600, color: '#ffffff', bg: '#000000', bgOpacity: 55, outline: 1, shadow: 1, pos: 'bottom', x: 0, y: 0, delay: 0, pad: 6, opacity: 100 },
    compact: { font: 'system', size: 15, weight: 500, color: '#ffffff', bg: '#000000', bgOpacity: 45, outline: 0, shadow: 0, pos: 'bottom', x: 0, y: 0, delay: 0, pad: 3, opacity: 95 },
    large: { font: 'system', size: 32, weight: 700, color: '#ffffff', bg: '#000000', bgOpacity: 60, outline: 2, shadow: 1, pos: 'bottom', x: 0, y: 0, delay: 0, pad: 10, opacity: 100 },
    contrast: { font: 'humanist', size: 26, weight: 800, color: '#ffe600', bg: '#000000', bgOpacity: 100, outline: 2, shadow: 0, pos: 'bottom', x: 0, y: 0, delay: 0, pad: 8, opacity: 100 }
  };
  const STORAGE = 'baxfilm.sub.v2';
  const RANGES = {
    size: [10, 60, 22], weight: [300, 900, 600], bgOpacity: [0, 100, 55], pad: [0, 24, 6],
    opacity: [20, 100, 100], x: [-40, 40, 0], y: [-30, 30, 0], delay: [-10, 10, 0], outline: [0, 2, 1]
  };
  let settings = Object.assign({}, PRESETS.default);
  let tracks = [];
  let activeId = null;
  let lastText = null;

  function clampValue(key, value) {
    const range = RANGES[key];
    const number = Number(value);
    if (!range) return value;
    if (!Number.isFinite(number)) return range[2];
    return Math.min(range[1], Math.max(range[0], number));
  }
  function loadSettings() {
    try {
      const saved = JSON.parse(localStorage.getItem(STORAGE) || 'null');
      if (saved && typeof saved === 'object') settings = Object.assign({}, PRESETS.default, saved);
      // migrate the earlier single offset preference
      const legacy = Number(localStorage.getItem('baxfilm.anime.offset'));
      if (!saved && Number.isFinite(legacy) && legacy) settings.delay = legacy;
    } catch (_) {}
    Object.keys(RANGES).forEach(function (key) { settings[key] = clampValue(key, settings[key]); });
    if (!FONTS[settings.font]) settings.font = 'system';
    if (!['bottom', 'middle', 'top'].includes(settings.pos)) settings.pos = 'bottom';
  }
  function saveSettings() {
    try { localStorage.setItem(STORAGE, JSON.stringify(settings)); } catch (_) {}
  }
  function hexToRgba(hex, alphaPercent) {
    const m = /^#?([0-9a-f]{6})$/i.exec(hex || '');
    const value = m ? m[1] : '000000';
    const r = parseInt(value.slice(0, 2), 16), g = parseInt(value.slice(2, 4), 16), b = parseInt(value.slice(4, 6), 16);
    return 'rgba(' + r + ',' + g + ',' + b + ',' + (alphaPercent / 100).toFixed(2) + ')';
  }
  function outlineShadow() {
    const parts = [];
    const o = Number(settings.outline);
    if (o >= 1) {
      const w = o >= 2 ? 2 : 1;
      [[-w, 0], [w, 0], [0, -w], [0, w], [-w, -w], [w, w], [-w, w], [w, -w]].forEach(function (d) {
        parts.push(d[0] + 'px ' + d[1] + 'px 0 #000');
      });
    }
    if (Number(settings.shadow)) parts.push('0 3px 10px rgba(0,0,0,.75)');
    return parts.length ? parts.join(',') : 'none';
  }
  /* Every control writes CSS variables on the overlay, so changes show at once with no reload. */
  function applySettings() {
    const st = overlay.style;
    st.setProperty('--sub-font', FONTS[settings.font]);
    st.setProperty('--sub-size', settings.size + 'px');
    st.setProperty('--sub-weight', String(settings.weight));
    st.setProperty('--sub-color', settings.color);
    st.setProperty('--sub-bg', hexToRgba(settings.bg, settings.bgOpacity));
    st.setProperty('--sub-pad', settings.pad + 'px');
    st.setProperty('--sub-opacity', String(settings.opacity / 100));
    st.setProperty('--sub-shadow', outlineShadow());
    st.setProperty('--sub-x', settings.x + '%');
    st.setProperty('--sub-y', settings.y + '%');
    overlay.dataset.pos = settings.pos;
    reflectControls();
    saveSettings();
    lastText = null;
    render();
  }
  function reflectControls() {
    const map = { subFont: 'font', subSize: 'size', subWeight: 'weight', subColor: 'color', subBg: 'bg',
      subBgOpacity: 'bgOpacity', subOutline: 'outline', subShadow: 'shadow', subPos: 'pos', subX: 'x', subY: 'y',
      subDelay: 'delay', subPad: 'pad', subOpacity: 'opacity' };
    Object.keys(map).forEach(function (cid) {
      const input = el(cid);
      if (!input) return;
      if (input.type === 'checkbox') input.checked = !!Number(settings[map[cid]]);
      else if (document.activeElement !== input) input.value = String(settings[map[cid]]);
    });
    el('subSizeVal').textContent = settings.size + ' px';
    el('subWeightVal').textContent = String(settings.weight);
    el('subBgOpacityVal').textContent = settings.bgOpacity + '%';
    el('subPadVal').textContent = settings.pad + ' px';
    el('subOpacityVal').textContent = settings.opacity + '%';
    el('subXVal').textContent = settings.x + '%';
    el('subYVal').textContent = settings.y + '%';
    el('subDelayVal').textContent = (settings.delay >= 0 ? '+' : '') + Number(settings.delay).toFixed(1) + ' s';
    document.querySelectorAll('[data-preset]').forEach(function (b) {
      b.classList.toggle('is-active', JSON.stringify(PRESETS[b.dataset.preset]) === JSON.stringify(pickPresetKeys(PRESETS[b.dataset.preset])));
    });
  }
  function pickPresetKeys(p) {
    const out = {};
    Object.keys(p).forEach(function (k) { out[k] = settings[k]; });
    return out;
  }

  /* ----- tracks ----- */
  function activeCues() {
    const t = tracks.find(function (x) { return x.id === activeId; });
    return (t && t.cues) || [];
  }
  function renderTrackList() {
    trackSel.textContent = '';
    const none = document.createElement('option');
    none.value = ''; none.textContent = root.dataset.trackOff;
    trackSel.appendChild(none);
    tracks.forEach(function (t) {
      const o = document.createElement('option');
      o.value = t.id; o.textContent = t.name;
      trackSel.appendChild(o);
    });
    trackSel.value = activeId || '';
  }

  /* ----- clock and rendering ----- */
  function currentTime() {
    if (!clock) return null;
    return clock.time + (clock.playing ? (performance.now() - clock.at) / 1000 * clock.rate : 0);
  }
  function hideText() {
    if (!overlay.hidden) overlay.hidden = true;
    if (lastText !== '') { track.textContent = ''; lastText = ''; }
  }
  function render() {
    const cues = activeCues();
    if (!cues.length || !clock || frame.hidden) { hideText(); return; }
    const time = currentTime() - settings.delay;
    const text = cues.filter(function (cue) { return time >= cue.start && time < cue.end; })
      .map(function (cue) { return cue.text; }).join('\n');
    if (text !== lastText) { track.textContent = text; lastText = text; }
    overlay.hidden = !text;
  }
  function updateSyncBadge() {
    const fresh = clock && performance.now() - lastSignal < 2000;
    syncBadge.dataset.state = fresh ? 'on' : (clock ? 'stale' : 'wait');
    syncBadge.textContent = fresh ? root.dataset.syncOn : (clock ? root.dataset.syncStale : root.dataset.syncWait);
  }

  /* ----- episodes and embed (unchanged logic) ----- */
  function json(url) {
    return fetch(url, { credentials: 'same-origin' }).then(function (response) { return response.json(); });
  }
  function setLoading(on) { loading.hidden = !on; el('animeOverlayText').textContent = root.dataset.loading; }
  function updateList() {
    const list = el('epList');
    list.textContent = '';
    episodes.forEach(function (ep) {
      const li = document.createElement('li'), button = document.createElement('button');
      button.type = 'button';
      button.className = 'ep-item' + (ep.number === current ? ' is-active' : '');
      if (ep.number === current) button.setAttribute('aria-current', 'true');
      if (ep.image) {
        const img = document.createElement('img');
        img.src = ep.image; img.alt = ''; img.loading = 'lazy'; button.appendChild(img);
      } else {
        const n = document.createElement('span');
        n.className = 'anime-ep-noimg'; n.textContent = ep.number; button.appendChild(n);
      }
      const title = document.createElement('span');
      title.className = 'ep-item-text';
      title.textContent = ep.title || root.dataset.episodeLabel + ' ' + ep.number;
      button.appendChild(title);
      button.addEventListener('click', function () { play(ep.number); });
      li.appendChild(button); list.appendChild(li);
    });
    const index = episodes.findIndex(function (ep) { return ep.number === current; });
    el('prevEp').disabled = index <= 0;
    el('nextEp').disabled = index < 0 || index >= episodes.length - 1;
    const ep = episodes[index];
    el('nowEpisode').textContent = ep ? ep.title || root.dataset.episodeLabel + ' ' + ep.number : '';
  }
  function play(number) {
    current = number;
    const seq = ++request;
    clock = null; lastText = null; hideText();
    error.hidden = true; status.hidden = true; setLoading(true);
    updateList();
    frame.onload = null; frame.hidden = true; frame.removeAttribute('src');
    json('/api/anime/watch?anilist_id=' + id + '&ep=' + number + '&audio=' + encodeURIComponent(audio.value))
      .then(function (body) {
        if (seq !== request) return;
        if (!body.ok || !body.data || !body.data.embed_url) throw new Error('No embed');
        frame.onload = function () { if (seq === request) setLoading(false); };
        frame.src = body.data.embed_url; frame.hidden = false;
      }).catch(function () {
        if (seq !== request) return;
        setLoading(false); el('animeErrorText').textContent = root.dataset.error; error.hidden = false;
      });
  }
  el('prevEp').addEventListener('click', function () {
    const i = episodes.findIndex(function (ep) { return ep.number === current; });
    if (i > 0) play(episodes[i - 1].number);
  });
  el('nextEp').addEventListener('click', function () {
    const i = episodes.findIndex(function (ep) { return ep.number === current; });
    if (i >= 0 && i < episodes.length - 1) play(episodes[i + 1].number);
  });
  audio.addEventListener('change', function () { if (current !== null) play(current); });
  el('animeRetry').addEventListener('click', function () { if (current !== null) play(current); });
  el('epStatus').textContent = root.dataset.loading;
  json('/api/anime/episodes/' + id).then(function (body) {
    if (!body.ok) throw new Error('Episodes unavailable');
    episodes = (body.data && body.data.episodes) || [];
    el('epStatus').textContent = '';
    updateList();
    if (episodes.length) {
      const requested = episodes.find(function (ep) { return ep.number === Number(root.dataset.startEp); });
      play((requested || episodes[0]).number);
    }
  }).catch(function () { el('epStatus').textContent = root.dataset.error; });

  /* ----- playback clock from the embed (same protocol as before) ----- */
  function origin() { try { return new URL(frame.src).origin; } catch (_) { return null; } }
  window.addEventListener('message', function (event) {
    if (frame.hidden || event.source !== frame.contentWindow || event.origin !== origin()) return;
    let p = event.data;
    if (typeof p === 'string') {
      try { p = JSON.parse(p); } catch (_) { return; }
    }
    if (!p || typeof p !== 'object') return;
    if (!(p.channel === 'megacloud' && ['time', 'complete'].includes(p.event)) &&
        p.type !== 'watching-log' && p.type !== 'PLAYER_EVENT' && p.name !== 'getState' && p.name !== 'getStatus') return;
    const d = p.data && typeof p.data === 'object' ? p.data : p;
    const raw = d.currentTime ?? d.time ?? d.position;
    if (raw === undefined || raw === null) return;
    const time = Number(raw);
    if (!Number.isFinite(time) || time < 0) return;
    const state = String(d.event || d.type || d.name || '').toLowerCase();
    let playing = clock ? clock.playing : false;
    if (typeof d.playing === 'boolean') playing = d.playing;
    else if (typeof d.paused === 'boolean') playing = !d.paused;
    else if (/pause|complete|ended/.test(state)) playing = false;
    else if (/play|^time$/.test(state) || p.type === 'watching-log') playing = true;
    clock = { time: time, at: performance.now(), playing: playing, rate: Number(d.playbackRate || d.rate) || 1 };
    lastSignal = performance.now();
    status.hidden = true;
    render();
  });
  setInterval(function () { render(); updateSyncBadge(); }, 50);

  /* ----- server-side subtitle tracks: persisted per user and anime ----- */
  const UPLOAD_LIMIT = 1024 * 1024;
  function apiJson(url, options) {
    return fetch(url, Object.assign({ credentials: 'same-origin' }, options || {})).then(function (r) {
      return r.json().catch(function () { return { ok: false }; }).then(function (body) { body.status = r.status; return body; });
    });
  }
  function setStatus(text) { status.textContent = text || ''; status.hidden = !text; }
  function currentTrack() { return tracks.find(function (x) { return x.id === activeId; }) || null; }
  function syncTrackButtons() {
    const t = currentTrack();
    el('subReplaceBtn').disabled = !t;
    el('subDeleteBtn').disabled = !t;
  }
  function refreshTracks() {
    return apiJson('/api/anime/subtitles?anilist_id=' + id).then(function (body) {
      if (!body.ok) return;
      tracks = (body.data.tracks || []).map(function (row) {
        const prev = tracks.find(function (x) { return x.sid === row.id; });
        return { id: 's' + row.id, sid: row.id, name: row.label, cues: prev ? prev.cues : null };
      });
      if (activeId && !tracks.some(function (x) { return x.id === activeId; })) activeId = null;
      renderTrackList();
      syncTrackButtons();
    }).catch(function () {});
  }
  function ensureCues(entry) {
    if (!entry) return Promise.resolve(null);
    if (entry.cues) return Promise.resolve(entry.cues);
    return fetch('/api/anime/subtitles/' + entry.sid + '/content', { credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error('content'); return r.text(); })
      .then(function (text) { entry.cues = SubtitleParser.parse(text, 'track.vtt'); return entry.cues; });
  }
  function selectTrack(value) {
    activeId = value || null;
    lastText = null;
    syncTrackButtons();
    const entry = currentTrack();
    render();
    if (!entry) return;
    ensureCues(entry).then(function () {
      if (activeId === entry.id) { lastText = null; render(); }
    }).catch(function () { setStatus(root.dataset.invalid); });
  }
  function uploadTrack(file, replaceSid) {
    if (!file) return;
    if (file.size > UPLOAD_LIMIT) { setStatus(root.dataset.tooLarge); return; }
    const data = new FormData();
    data.append('subtitle', file, file.name);
    data.append('anilist_id', String(id));
    if (replaceSid) data.append('replace_id', String(replaceSid));
    setStatus(root.dataset.uploading);
    apiJson('/api/anime/subtitles', { method: 'POST', headers: { 'X-CSRFToken': BOZ.csrf() }, body: data })
      .then(function (body) {
        if (!body.ok) { setStatus(body.message || root.dataset.invalid); return null; }
        return refreshTracks().then(function () {
          const saved = tracks.find(function (x) { return x.sid === body.data.id; });
          if (replaceSid) {
            const old = tracks.find(function (x) { return x.sid === replaceSid; });
            if (old) old.cues = null;
          }
          if (saved) selectTrack(saved.id);
          setStatus(root.dataset.loaded);
        });
      }).catch(function () { setStatus(root.dataset.invalid); });
  }
  el('subUploadBtn').addEventListener('click', function () { el('subFileInput').click(); });
  el('subFileInput').addEventListener('change', function (event) {
    const file = event.target.files[0]; event.target.value = '';
    uploadTrack(file, null);
  });
  el('subReplaceBtn').addEventListener('click', function () { el('subReplaceInput').click(); });
  el('subReplaceInput').addEventListener('change', function (event) {
    const file = event.target.files[0]; event.target.value = '';
    const t = currentTrack();
    if (t) uploadTrack(file, t.sid);
  });
  el('subDeleteBtn').addEventListener('click', function () {
    const t = currentTrack();
    if (!t || !window.confirm(root.dataset.confirmDelete)) return;
    apiJson('/api/anime/subtitles/' + t.sid, { method: 'DELETE', headers: { 'X-CSRFToken': BOZ.csrf() } })
      .then(function (body) {
        if (!body.ok) { setStatus(body.message || root.dataset.invalid); return; }
        activeId = null; lastText = null;
        refreshTracks().then(function () { render(); });
        setStatus(root.dataset.deleted);
      }).catch(function () { setStatus(root.dataset.invalid); });
  });

  /* ----- track selection, switching while playing ----- */
  trackSel.addEventListener('change', function () { selectTrack(trackSel.value || null); });

  /* ----- preferences: server copy is authoritative, localStorage is a cache ----- */
  let prefsTimer = null;
  function sendPrefs(keepalive) {
    return fetch('/api/anime/subtitle-prefs', {
      method: 'POST', credentials: 'same-origin', keepalive: !!keepalive,
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': BOZ.csrf() },
      body: JSON.stringify(settings)
    }).catch(function () {});
  }
  function savePrefsSoon() {
    clearTimeout(prefsTimer);
    prefsTimer = setTimeout(function () { prefsTimer = null; sendPrefs(false); }, 400);
  }
  // A change followed quickly by a reload or navigation must still be saved.
  window.addEventListener('pagehide', function () {
    if (!prefsTimer) return;
    clearTimeout(prefsTimer); prefsTimer = null;
    sendPrefs(true);
  });
  function loadPrefsFromServer() {
    apiJson('/api/anime/subtitle-prefs').then(function (body) {
      if (!body.ok || !body.data || !Object.keys(body.data).length) return;
      settings = Object.assign({}, PRESETS.default, settings, body.data);
      Object.keys(RANGES).forEach(function (key) { settings[key] = clampValue(key, settings[key]); });
      applySettings();
    }).catch(function () {});
  }

  /* ----- Aa panel ----- */
  aaBtn.addEventListener('click', function () {
    panel.hidden = !panel.hidden;
    aaBtn.setAttribute('aria-expanded', String(!panel.hidden));
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !panel.hidden) { panel.hidden = true; aaBtn.setAttribute('aria-expanded', 'false'); aaBtn.focus(); }
  });

  /* Every control writes its value, then applies it immediately. */
  const inputs = {
    subFont: ['font', 'string'], subSize: ['size', 'number'], subWeight: ['weight', 'number'],
    subColor: ['color', 'string'], subBg: ['bg', 'string'], subBgOpacity: ['bgOpacity', 'number'],
    subOutline: ['outline', 'number'], subShadow: ['shadow', 'bool'], subPos: ['pos', 'string'],
    subX: ['x', 'number'], subY: ['y', 'number'], subDelay: ['delay', 'number'],
    subPad: ['pad', 'number'], subOpacity: ['opacity', 'number']
  };
  Object.keys(inputs).forEach(function (cid) {
    const control = el(cid);
    if (!control) return;
    const key = inputs[cid][0], kind = inputs[cid][1];
    control.addEventListener('input', function () {
      if (kind === 'number') settings[key] = clampValue(key, control.value);
      else if (kind === 'bool') settings[key] = control.checked ? 1 : 0;
      else settings[key] = control.value;
      if (key === 'font' && !FONTS[settings.font]) settings.font = 'system';
      applySettings();
      savePrefsSoon();
    });
  });
  document.querySelectorAll('[data-preset]').forEach(function (button) {
    button.addEventListener('click', function () {
      const preset = PRESETS[button.dataset.preset];
      if (!preset) return;
      settings = Object.assign({}, preset);
      applySettings();
      savePrefsSoon();
    });
  });
  el('subReset').addEventListener('click', function () {
    settings = Object.assign({}, PRESETS.default);
    applySettings();
    savePrefsSoon();
  });

  /* ----- fullscreen on the whole player (AniFlow frame + subtitle overlay together) ----- */
  const fsBtn = el('subFsBtn');
  if (fsBtn) {
    if (!document.fullscreenEnabled || !shell.requestFullscreen) fsBtn.hidden = true;
    fsBtn.addEventListener('click', function () {
      if (document.fullscreenElement) document.exitFullscreen();
      else shell.requestFullscreen().catch(function () {});
    });
  }

  /* ----- boot ----- */
  loadSettings();
  applySettings();
  renderTrackList();
  updateSyncBadge();
  refreshTracks();
  loadPrefsFromServer();
})();
