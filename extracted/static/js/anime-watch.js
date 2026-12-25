(function () {
  'use strict';
  const root = document.getElementById('watchRoot');
  if (!root) return;
  const el = function (id) { return document.getElementById(id); };
  const frame = el('animeFrame'), overlay = el('subtitleOverlay'), track = el('subtitleTrack');
  const loading = el('animeOverlay'), error = el('animeErrorBox'), status = el('subtitleStatus');
  const audio = el('audioSel'), panel = el('subSettingsModal'), offset = el('subOffset');
  const toggle = el('subToggleBtn'), settings = el('subSettingsBtn');
  const id = Number(root.dataset.anilistId);
  let episodes = [], current = null, cues = [], enabled = true, clock = null;
  let offsetSeconds = 0, lastText = null, request = 0;
  try { offsetSeconds = Math.max(-4, Math.min(4, Number(localStorage.getItem('baxfilm.anime.offset')) || 0)); } catch (_) {}
  offset.value = offsetSeconds;
  function showOffset() { el('subOffsetVal').textContent = offsetSeconds.toFixed(1) + ' s'; }
  showOffset();

  function json(url) {
    return fetch(url, { credentials: 'same-origin' }).then(function (response) { return response.json(); });
  }
  function setLoading(on) { loading.hidden = !on; el('animeOverlayText').textContent = root.dataset.loading; }
  function updateList() {
    const list = el('epList');
    list.textContent = '';
    episodes.forEach(function (ep, index) {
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
    clock = null; lastText = null; overlay.hidden = true; track.textContent = '';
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
    status.hidden = true;
    render();
  });
  function render() {
    if (!enabled || !cues.length || !clock || frame.hidden) { overlay.hidden = true; return; }
    const time = clock.time + (clock.playing ? (performance.now() - clock.at) / 1000 * clock.rate : 0) - offsetSeconds;
    const text = cues.filter(function (cue) { return time >= cue.start && time < cue.end; })
      .map(function (cue) { return cue.text; }).join('\n');
    if (text !== lastText) { track.textContent = text; lastText = text; }
    overlay.hidden = !text;
  }
  setInterval(function () { render(); }, 50);
  el('subUploadBtn').addEventListener('click', function () { el('subFileInput').click(); });
  el('subFileInput').addEventListener('change', async function (event) {
    const file = event.target.files[0]; event.target.value = '';
    if (!file) return;
    try {
      if (file.size > 5 * 1024 * 1024) throw new Error('Too large');
      const bytes = await file.arrayBuffer(), head = new Uint8Array(bytes);
      const encoding = head[0] === 255 && head[1] === 254 ? 'utf-16le' : head[0] === 254 && head[1] === 255 ? 'utf-16be' : 'utf-8';
      let text;
      try { text = new TextDecoder(encoding, { fatal: true }).decode(bytes); }
      catch (_) { text = new TextDecoder('windows-1256').decode(bytes); }
      const parsed = SubtitleParser.parse(text, file.name);
      if (!parsed.length) throw new Error('No cues');
      cues = parsed; enabled = true; lastText = null; toggle.hidden = false;
      updateToggle(); status.textContent = root.dataset.syncWait; status.hidden = !!clock;
      render();
    } catch (_) { status.textContent = root.dataset.invalid; status.hidden = false; }
  });
  function updateToggle() { toggle.textContent = enabled ? root.dataset.hide : root.dataset.show; }
  toggle.addEventListener('click', function () { enabled = !enabled; updateToggle(); render(); });
  settings.addEventListener('click', function () {
    panel.hidden = !panel.hidden; settings.setAttribute('aria-expanded', String(!panel.hidden));
  });
  offset.addEventListener('input', function () {
    offsetSeconds = Math.max(-4, Math.min(4, Number(offset.value) || 0));
    try { localStorage.setItem('baxfilm.anime.offset', String(offsetSeconds)); } catch (_) {}
    showOffset(); render();
  });
})();
