/* BOZFILM synchronised video player.
 *
 * - Controllers (owner, moderators, admins) drive play / pause / seek / speed. Each action is
 *   sent to the server as a Socket.IO "playback_control" event and broadcast to the room.
 * - Everyone else receives "playback_update" and "room_state" events and aligns their player
 *   to the server clock (expected = position + (now - updated_at) * rate while playing).
 * - Late joiners receive the current snapshot immediately after joining.
 */
(function () {
/* Swap a control's SVG icon from the sprite (keeps the sprite-based look). */
function setIcon(el, name) {
  if (!el) return;
  el.innerHTML = '<svg class="ic" aria-hidden="true"><use href="#i-' + name + '"></use></svg>';
}
  'use strict';

  const BOZ = (window.BOZ = window.BOZ || {});
  const DRIFT_HARD = 0.8; // seconds: snap immediately when a difference is larger than this
  const DRIFT_GUEST = 0.6; // seconds before a guest seeks to the shared position

  BOZ.video = {
    init: function (socket, cfg) {
      const video = document.getElementById('bozVideo');
      const player = document.getElementById('player');
      if (!video || !player) return;
      const ui = {
        play: document.getElementById('btnPlay'),
        big: document.getElementById('bigPlay'),
        back: document.getElementById('btnBack'),
        fwd: document.getElementById('btnFwd'),
        seek: document.getElementById('seek'),
        cur: document.getElementById('timeCur'),
        dur: document.getElementById('timeDur'),
        mute: document.getElementById('btnMute'),
        volume: document.getElementById('volume'),
        rate: document.getElementById('rate'),
        subs: document.getElementById('subs'),
        full: document.getElementById('btnFull'),
        empty: document.getElementById('playerEmpty'),
        loading: document.getElementById('playerLoading'),
        banner: document.getElementById('playerBanner'),
        track: document.getElementById('bozTrack'),
      };

      let controller = false; // Enable controls after the room state arrives.
      let snapshot = null;
      let clockOffset = 0;
      let clockSamples = [];       // {offset, rtt} from time_sync probes (seconds)
      let lastUpdatedAt = 0;       // newest playback stamp applied; older updates are rejected
      const lastSentAt = {};       // action -> ms, drops accidental duplicate commands
      // Read-only measurements (no UI depends on them): used to verify synchronisation.
      const syncStats = { applied: 0, stale: 0, duplicates: 0, seeks: 0, rateCorrections: 0,
        driftMs: [], eventLagMs: [], rttMs: null, offsetMs: null, probes: 0 };
      window.BOZ_SYNC = syncStats;
      function recordSample(list, value) { list.push(value); if (list.length > 300) list.shift(); }
      let seeking = false;
      // The source is attached through attachSource (hls.js for .m3u8), never as a native src attribute.
      const initialSrc = video.dataset.initialSrc || '';
      const initialSub = video.dataset.initialSub || '';
      let currentSource = '';
      let currentSubtitle = '';
      let parsedCues = [];
      let cueMaxEnds = [];
      let parsedCuesUrl = '';
      let subLoadSeq = 0;
      let lastSubText = null;
      let subOffsetSec = 0;
      let subEnabled = true;
      let subtitlePreference = localStorage.getItem('boz_sub_enabled') !== 'off';

      // Timing corrections belong to a subtitle file, since releases can differ.
      function subtitleOffsetKey(src) {
        return 'boz_sub_offset_file:' + encodeURIComponent(src);
      }

      function readSubtitleOffset(src) {
        if (!src) return 0;
        const value = Number(localStorage.getItem(subtitleOffsetKey(src)) || 0);
        return isFinite(value) ? Math.max(-15, Math.min(15, value)) : 0;
      }

      function serverNow() {
        return Date.now() / 1000 + clockOffset;
      }

      // NTP-style probe: the server answers with its clock. Assuming the reply took half the
      // round trip, offset = server - (send + rtt/2). The lowest-RTT sample is the most accurate.
      function probeClock() {
        if (!socket.connected) return;
        const t0 = Date.now();
        socket.emit('time_sync', {}, function (reply) {
          if (!reply || !isFinite(reply.server)) return;
          const rtt = (Date.now() - t0) / 1000;
          clockSamples.push({ offset: reply.server - (t0 / 1000 + rtt / 2), rtt: rtt });
          if (clockSamples.length > 16) clockSamples.shift();
          const best = clockSamples.reduce(function (a, b) { return b.rtt < a.rtt ? b : a; });
          clockOffset = best.offset;
          syncStats.probes = clockSamples.length;
          syncStats.rttMs = Math.round(best.rtt * 1000);
          syncStats.offsetMs = Math.round(best.offset * 1000);
        });
      }

      function expectedPosition(state) {
        if (!state) return 0;
        if (state.playing) {
          // position is already evaluated at server_time when the snapshot is made.
          return state.position + Math.max(0, serverNow() - state.server_time) * state.rate;
        }
        return state.position;
      }

      function showBanner(text, kind) {
        if (!ui.banner) return;
        ui.banner.textContent = text;
        ui.banner.className = 'player-banner is-' + (kind || 'error');
        ui.banner.hidden = false;
      }

      function hideBanner() {
        if (ui.banner) ui.banner.hidden = true;
      }

      function setLoading(on) {
        if (ui.loading) ui.loading.hidden = !on;
      }

      function setEmpty(on) {
        if (ui.empty) ui.empty.hidden = !on;
      }

      function setControllerUI() {
        const locked = !controller;
        [ui.play, ui.back, ui.fwd, ui.seek, ui.rate].forEach(function (el) {
          if (el) el.disabled = locked;
        });
        player.setAttribute('data-controller', controller ? 'true' : 'false');
      }

      function updateMuteIcon() {
        if (ui.mute) setIcon(ui.mute, video.muted || video.volume === 0 ? 'mute' : 'volume');
      }

      function updatePlayIcon() {
        if (ui.play) setIcon(ui.play, video.paused ? 'play' : 'pause');
        if (ui.big) ui.big.hidden = !video.paused || !snapshot || !snapshot.playing;
      }

      function updateTimes() {
        if (ui.cur) ui.cur.textContent = BOZ.fmtTime(video.currentTime);
        if (ui.dur) ui.dur.textContent = BOZ.fmtTime(video.duration);
        if (ui.seek && !seeking && isFinite(video.duration)) {
          ui.seek.max = String(video.duration);
          ui.seek.value = String(video.currentTime);
          ui.seek.style.setProperty('--seek-progress', (video.duration > 0 ? video.currentTime / video.duration * 100 : 0) + '%');
        }
      }

      function send(action, extra) {
        if (!controller) return;
        const now = Date.now();
        // A double click or repeated key press must not become two identical commands (seeks are exempt).
        if (action !== 'seek' && lastSentAt[action] && now - lastSentAt[action] < 200) { syncStats.duplicates++; return; }
        lastSentAt[action] = now;
        // sent_at lets the server add back the one-way delay to the sampled position.
        socket.emit('playback_control', Object.assign({ action: action, position: video.currentTime, sent_at: serverNow() }, extra || {}));
      }

      
      function applySubStyle() {
        const size = localStorage.getItem('boz_sub_size') || '20';
        const color = localStorage.getItem('boz_sub_color') || '#ffffff';
        const bg = localStorage.getItem('boz_sub_bg') || '55';
        const pos = localStorage.getItem('boz_sub_pos') || 'bottom';
        const root = document.documentElement;
        root.style.setProperty('--sub-size', size + 'px');
        root.style.setProperty('--sub-color', color);
        root.style.setProperty('--sub-bg', 'rgba(0,0,0,' + (Number(bg) / 100) + ')');
        const ov = document.getElementById('subOverlay');
        if (ov) {
          ov.style.fontSize = size + 'px';
          ov.style.color = color;
          ov.style.background = 'rgba(0,0,0,' + (Number(bg) / 100) + ')';
          ov.dataset.pos = pos;
        }
        const sizeEl = document.getElementById('subSize');
        const colorEl = document.getElementById('subColor');
        const bgEl = document.getElementById('subBg');
        const posEl = document.getElementById('subPos');
        if (sizeEl) sizeEl.value = size;
        if (colorEl) colorEl.value = color;
        if (bgEl) bgEl.value = bg;
        if (posEl) posEl.value = pos;
        const syncVal = document.getElementById('subSyncVal');
        if (syncVal) {
          const sign = subOffsetSec > 0 ? '+' : '';
          syncVal.textContent = sign + subOffsetSec.toFixed(1) + ' ' + (BOZ.t('room.sub_sec') || 's');
        }
        const aaBtn = document.getElementById('btnSubStyle');
        if (aaBtn) {
          aaBtn.classList.toggle('has-offset', Math.abs(subOffsetSec) >= 0.1);
          aaBtn.title = Math.abs(subOffsetSec) >= 0.1
            ? (BOZ.t('room.sub_settings') + ' (' + (subOffsetSec > 0 ? '+' : '') + subOffsetSec.toFixed(1) + 's)')
            : BOZ.t('room.sub_settings');
        }
      }

      function parseVttTimestamp(raw) {
        const clean = String(raw || '').trim().replace(',', '.');
        const m = clean.match(/^(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:\.(\d{1,3}))?$/);
        if (!m) return NaN;
        const h = Number(m[1] || 0);
        const min = Number(m[2] || 0);
        const sec = Number(m[3] || 0);
        const ms = Number((m[4] || '0').padEnd(3, '0').slice(0, 3));
        return h * 3600 + min * 60 + sec + ms / 1000;
      }

      function parseVttCues(rawText) {
        const text = String(rawText || '')
          .replace(/^\uFEFF/, '')
          .replace(/\r\n/g, '\n')
          .replace(/\r/g, '\n');
        const blocks = text.split(/\n{2,}/);
        const cues = [];
        for (let i = 0; i < blocks.length; i++) {
          const lines = blocks[i].split('\n');
          if (!lines.length) continue;
          const head = lines[0].trim();
          if (!head || head.indexOf('WEBVTT') === 0 || head.indexOf('NOTE') === 0 || head.indexOf('STYLE') === 0 || head.indexOf('REGION') === 0) {
            if (lines.length === 1 || lines.every(function (ln) { return ln.indexOf('-->') < 0; })) continue;
          }
          let timeIdx = -1;
          for (let k = 0; k < lines.length; k++) {
            if (lines[k].indexOf('-->') >= 0) {
              timeIdx = k;
              break;
            }
          }
          if (timeIdx < 0) continue;
          const arrowParts = lines[timeIdx].split('-->');
          if (arrowParts.length < 2) continue;
          const start = parseVttTimestamp(arrowParts[0]);
          const endToken = arrowParts[1].trim().split(/\s+/)[0];
          const end = parseVttTimestamp(endToken);
          if (!isFinite(start) || !isFinite(end) || end <= start) continue;
          const payload = lines
            .slice(timeIdx + 1)
            .join('\n')
            .replace(/<\/?(?:i|b|u|c(?:\.[^>]*)?|v(?:\s+[^>]*)?|lang(?:\s+[^>]*)?)>/gi, '')
            .trim();
          if (!payload) continue;
          cues.push({ start: start, end: end, text: payload });
        }
        cues.sort(function (a, b) {
          return a.start - b.start || a.end - b.end;
        });
        return cues;
      }

      function activeCueText(atTime) {
        const lines = [];
        const t = Number(atTime) || 0;
        if (parsedCuesUrl === currentSubtitle && parsedCues.length) {
          // Find the last cue that has started, then include overlapping cues.
          let lo = 0;
          let hi = parsedCues.length;
          while (lo < hi) {
            const mid = Math.floor((lo + hi) / 2);
            if (parsedCues[mid].start <= t) lo = mid + 1;
            else hi = mid;
          }
          let first = lo;
          while (first > 0 && cueMaxEnds[first - 1] > t) first--;
          for (let i = first; i < lo; i++) {
            const c = parsedCues[i];
            if (t >= c.start && t < c.end) lines.push(c.text);
          }
        } else if (ui.track && ui.track.track) {
          const track = ui.track.track;
          try { if (track.mode === 'disabled') track.mode = 'hidden'; } catch (e) { /* some browsers */ }
          const cues = track.cues;
          if (cues && cues.length) {
            for (let j = 0; j < cues.length; j++) {
              const c = cues[j];
              if (t >= c.startTime && t < c.endTime) {
                lines.push(String(c.text || '').replace(/\r/g, ''));
              }
            }
          }
        }
        // de-dupe identical simultaneous lines
        const uniq = [];
        lines.forEach(function (ln) {
          if (ln && uniq.indexOf(ln) < 0) uniq.push(ln);
        });
        return uniq.join('\n').trim();
      }

      function refreshSubOverlay(mediaTime) {
        const ov = document.getElementById('subOverlay');
        if (!ov) return;
        if (!subEnabled || !currentSubtitle) {
          if (lastSubText !== '') {
            ov.hidden = true;
            ov.textContent = '';
            lastSubText = '';
          }
          return;
        }
        const now = (typeof mediaTime === 'number' && isFinite(mediaTime)) ? mediaTime : (video.currentTime || 0);
        // Hint: negative offset shifts subtitles earlier (when lagging behind audio); positive shifts later.
        const t = now - subOffsetSec;
        const text = activeCueText(t);
        if (text === lastSubText) return;
        lastSubText = text;
        if (text) {
          ov.textContent = text;
          ov.hidden = false;
        } else {
          ov.hidden = true;
          ov.textContent = '';
        }
      }

      function initSubStyleUi() {
        applySubStyle();
        const panel = document.getElementById('subPanel');
        const toggle = document.getElementById('btnSubStyle');
        if (toggle && panel) {
          toggle.addEventListener('click', function (ev) {
            ev.stopPropagation();
            panel.hidden = !panel.hidden;
            toggle.setAttribute('aria-expanded', panel.hidden ? 'false' : 'true');
          });
        }
        function bind(id, key) {
          const el = document.getElementById(id);
          if (!el) return;
          el.addEventListener('input', function () {
            localStorage.setItem(key, el.value);
            applySubStyle();
          });
        }
        bind('subSize', 'boz_sub_size');
        bind('subColor', 'boz_sub_color');
        bind('subBg', 'boz_sub_bg');
        const posEl = document.getElementById('subPos');
        if (posEl) {
          posEl.addEventListener('change', function () {
            localStorage.setItem('boz_sub_pos', posEl.value);
            applySubStyle();
          });
        }
        function bumpSync(delta) {
          subOffsetSec = Math.round((subOffsetSec + delta) * 10) / 10;
          if (subOffsetSec > 15) subOffsetSec = 15;
          if (subOffsetSec < -15) subOffsetSec = -15;
          if (currentSubtitle) localStorage.setItem(subtitleOffsetKey(currentSubtitle), String(subOffsetSec));
          applySubStyle();
          refreshSubOverlay();
        }
        const map = [
          ['subSyncMinus1', -1],
          ['subSyncMinus05', -0.5],
          ['subSyncMinus01', -0.1],
          ['subSyncPlus01', 0.1],
          ['subSyncPlus05', 0.5],
          ['subSyncPlus1', 1],
        ];
        map.forEach(function (pair) {
          const el = document.getElementById(pair[0]);
          if (el) el.addEventListener('click', function () { bumpSync(pair[1]); });
        });
        const reset = document.getElementById('subSyncReset');
        if (reset) reset.addEventListener('click', function () {
          subOffsetSec = 0;
          if (currentSubtitle) localStorage.setItem(subtitleOffsetKey(currentSubtitle), '0');
          applySubStyle();
          refreshSubOverlay();
        });
        const subToggle = document.getElementById('subToggle');
        if (subToggle) {
          subToggle.addEventListener('click', function () {
            if (!currentSubtitle) return;
            const next = subToggle.getAttribute('aria-pressed') !== 'true';
            subtitlePreference = next;
            localStorage.setItem('boz_sub_enabled', next ? 'on' : 'off');
            setSubtitles(next);
          });
        }
        const aaBtn = document.getElementById('btnSubStyle');
        const subPanelEl = document.getElementById('subPanel');
        if (aaBtn && subPanelEl) {
          document.addEventListener('click', function (ev) {
            if (subPanelEl.hidden) return;
            if (subPanelEl.contains(ev.target) || aaBtn.contains(ev.target)) return;
            subPanelEl.hidden = true;
            aaBtn.setAttribute('aria-expanded', 'false');
          });
        }
      }
      initSubStyleUi();

      document.querySelectorAll('.react-chip').forEach(function (btn) {
        btn.addEventListener('click', function () {
          const kind = btn.getAttribute('data-reaction');
          if (kind && window.BOZ && BOZ.socket) {
            try { BOZ.socket.emit('reaction', { kind: kind }); } catch (e) {}
          }
          // local floating emoji
          const layer = document.getElementById('reactionLayer');
          if (layer) {
            const span = document.createElement('span');
            span.className = 'float-react';
            span.textContent = btn.textContent;
            span.style.left = (20 + Math.random() * 60) + '%';
            layer.appendChild(span);
            setTimeout(function () { span.remove(); }, 1800);
          }
        });
      });


      function setSubtitles(on) {
        subEnabled = !!on && !!currentSubtitle;
        // Keep native tracks hidden; we render a custom bottom overlay (Chosfil-style).
        const tracks = video.textTracks;
        for (let i = 0; i < tracks.length; i++) {
          try { tracks[i].mode = 'hidden'; } catch (e) {}
        }
        if (ui.subs) ui.subs.value = subEnabled ? 'on' : 'off';
        const toggleBtn = document.getElementById('subToggle');
        const label = document.getElementById('subToggleLabel');
        if (toggleBtn) {
          toggleBtn.setAttribute('aria-pressed', subEnabled ? 'true' : 'false');
          toggleBtn.classList.toggle('is-on', subEnabled);
          toggleBtn.disabled = !currentSubtitle;
        }
        if (label) {
          label.textContent = subEnabled
            ? (BOZ.t('room.subtitles_on') || 'On')
            : (BOZ.t('room.subtitles_off') || 'Off');
        }
        const noneHint = document.getElementById('subNoneHint');
        if (noneHint) noneHint.hidden = !!currentSubtitle;
        if (!subEnabled) {
          const ov = document.getElementById('subOverlay');
          if (ov) { ov.hidden = true; ov.textContent = ''; }
          lastSubText = '';
        } else {
          lastSubText = null;
          refreshSubOverlay();
        }
      }


      let hlsInstance = null;
      function destroyHls() {
        if (hlsInstance) {
          hlsInstance.destroy();
          hlsInstance = null;
        }
      }
      function attachSource(src) {
        destroyHls();
        const isHls = /\.m3u8(\?|$)/i.test(src);
        if (isHls && window.Hls && window.Hls.isSupported()) {
          hlsInstance = new window.Hls({ enableWorker: true });
          hlsInstance.on(window.Hls.Events.ERROR, function (_event, detail) {
            if (!detail.fatal) return;
            const response = detail && detail.response;
            let rawStatus = response && (response.code !== undefined ? response.code : response.status);
            if (rawStatus && typeof rawStatus === 'object') {
              rawStatus = rawStatus.code !== undefined ? rawStatus.code : rawStatus.status;
            }
            const status = Number(rawStatus);
            let message = BOZ.t('js.video.load_error');
            if (Number.isInteger(status) && status >= 100 && status <= 599) {
              message = BOZ.t('js.anime.stream_http', status);
            } else if (detail && detail.type === window.Hls.ErrorTypes.NETWORK_ERROR) {
              message = BOZ.t('js.anime.stream_blocked');
            }
            destroyHls();
            showBanner(message + ' ' + BOZ.t('js.video.blocked_hint'), 'error');
            setLoading(false);
          });
          hlsInstance.loadSource(src);
          hlsInstance.attachMedia(video);
          return;
        }
        video.setAttribute('src', src);
        video.load();
      }

      function mountFallbackTrack(src, seq) {
        if (seq !== subLoadSeq || !src) return;
        const old = document.getElementById('bozTrack');
        const parent = old && old.parentNode ? old.parentNode : video;
        if (old) old.remove();
        const track = document.createElement('track');
        track.id = 'bozTrack';
        track.kind = 'subtitles';
        track.srclang = 'fa';
        track.label = 'FA';
        track.src = src;
        track.default = true;
        parent.appendChild(track);
        ui.track = track;

        function armTrack() {
          if (seq !== subLoadSeq) return;
          try {
            if (track.track) track.track.mode = 'hidden';
          } catch (e) {}
          lastSubText = null;
          refreshSubOverlay();
        }
        track.addEventListener('load', armTrack);
        setTimeout(armTrack, 120);
        setTimeout(armTrack, 600);
      }

      function attachSubtitleTrack(src) {
        const seq = ++subLoadSeq;
        parsedCues = [];
        cueMaxEnds = [];
        parsedCuesUrl = '';
        lastSubText = null;
        const old = document.getElementById('bozTrack');
        if (old) old.remove();
        ui.track = null;
        if (!src) {
          refreshSubOverlay();
          return;
        }
        // Fetch and parse WebVTT directly so cue timing is locked to the video frame
        // instead of waiting on the browser's delayed <track> cue updates.
        if (typeof window.fetch === 'function') {
          const isSameOrigin = src.charAt(0) === '/' || src.indexOf(window.location.origin) === 0;
          window.fetch(src, { credentials: isSameOrigin ? 'same-origin' : 'omit', cache: 'no-cache' })
            .then(function (res) {
              if (!res.ok) throw new Error('HTTP ' + res.status);
              return res.text();
            })
            .then(function (text) {
              if (seq !== subLoadSeq) return;
              const cues = parseVttCues(text);
              if (!cues.length) {
                mountFallbackTrack(src, seq);
                return;
              }
              parsedCues = cues;
              let maxEnd = 0;
              cueMaxEnds = cues.map(function (cue) {
                maxEnd = Math.max(maxEnd, cue.end);
                return maxEnd;
              });
              parsedCuesUrl = src;
              lastSubText = null;
              refreshSubOverlay();
            })
            .catch(function () {
              mountFallbackTrack(src, seq);
            });
        } else {
          mountFallbackTrack(src, seq);
        }
      }

      function setSubtitleOnly(subtitle) {
        currentSubtitle = subtitle || '';
        subOffsetSec = readSubtitleOffset(currentSubtitle);
        applySubStyle();
        attachSubtitleTrack(currentSubtitle || '');
        if (ui.subs && ui.subs.options[1]) ui.subs.options[1].disabled = !currentSubtitle;
        setSubtitles(!!currentSubtitle && subtitlePreference);
      }

      function setSource(src, subtitle) {
        if ((src || '') === currentSource) {
          if ((subtitle || '') !== currentSubtitle) setSubtitleOnly(subtitle || '');
          return;
        }
        hideBanner();
        currentSource = src || '';
        setSubtitleOnly(subtitle || '');

        if (!currentSource) {
          destroyHls();
          video.removeAttribute('src');
          video.load();
          setEmpty(true);
          setLoading(false);
          if (ui.big) ui.big.hidden = true;
          return;
        }
        setEmpty(false);
        setLoading(true);
        attachSource(currentSource);
      }

      function playSafely() {
        const attempt = video.play();
        if (attempt && typeof attempt.then === 'function') {
          attempt.then(function () { hideBanner(); }).catch(function () {
            if (ui.big) ui.big.hidden = false;
            showBanner(BOZ.t('js.video.click_to_sync'), 'info');
          });
        }
      }

      function applySnapshot(state, action, force) {
        if (!state) return;
        // Out-of-order or superseded updates must never move the room backwards.
        if (state.updated_at < lastUpdatedAt - 0.001) { syncStats.stale++; return; }
        if (state.updated_at <= lastUpdatedAt && !force) {
          // Same stamp (e.g. a periodic refresh): keep the clock reference fresh, change nothing else.
          snapshot = state;
          syncStats.duplicates++;
          return;
        }
        lastUpdatedAt = state.updated_at;
        snapshot = state;
        syncStats.applied++;
        if (action !== 'state' && action !== 'local') recordSample(syncStats.eventLagMs, Math.max(0, serverNow() - state.server_time) * 1000);

        if (ui.rate && ui.rate.querySelector('option[value="' + state.rate + '"]')) {
          ui.rate.value = String(state.rate);
        }
        if (video.playbackRate !== state.rate) video.playbackRate = state.rate;

        // Controllers already applied their own actions locally; ignore echoes of them.
        if (controller && action === 'local' && !force) {
          updatePlayIcon();
          return;
        }
        if (!currentSource) {
          updatePlayIcon();
          return;
        }

        // Buffering-aware: a stream that cannot play yet is never forced to start from the wrong frame.
        // The snapshot is kept and re-applied on 'canplay' (see below).
        if (video.readyState < 2) {
          if (!state.playing && !video.paused) video.pause();
          updatePlayIcon();
          return;
        }

        const target = Math.max(0, expectedPosition(state));
        const difference = Math.abs(video.currentTime - target);
        if (difference > (action === 'seek' ? 0.08 : DRIFT_HARD)) {
          video.currentTime = target;
          syncStats.seeks++;
        }
        if (state.playing) {
          if (video.paused) playSafely();
        } else if (!video.paused) {
          video.pause();
        }
        updatePlayIcon();
        updateTimes();
      }

      function togglePlay() {
        if (!controller) {
          showBanner(BOZ.t('js.video.controller_only'), 'info');
          return;
        }
        if (!currentSource) return;
        if (video.paused) {
          const attempt = video.play();
          const confirm = function () { send('play'); };
          if (attempt && typeof attempt.then === 'function') {
            attempt.then(confirm).catch(function () {
              showBanner(BOZ.t('js.video.load_error'), 'error');
            });
          } else {
            confirm();
          }
        } else {
          video.pause();
          send('pause');
        }
      }

      function seekTo(seconds) {
        if (!controller || !currentSource) return;
        const target = Math.max(0, Math.min(seconds, isFinite(video.duration) ? video.duration : seconds));
        video.currentTime = target;
        send('seek', { position: target });
      }

      function toggleFullscreen() {
        if (!document.fullscreenElement) {
          const request = player.requestFullscreen ? player.requestFullscreen() : player.webkitRequestFullscreen && player.webkitRequestFullscreen();
          if (request && request.catch) request.catch(function () {});
        } else {
          const exit = document.exitFullscreen ? document.exitFullscreen() : document.webkitExitFullscreen && document.webkitExitFullscreen();
          if (exit && exit.catch) exit.catch(function () {});
        }
      }

      /* -------------------------------------------------- user controls */
      if (ui.play) ui.play.addEventListener('click', togglePlay);
      if (ui.big) {
        ui.big.addEventListener('click', function () {
          if (controller) {
            togglePlay();
          } else {
            if (snapshot && snapshot.playing) {
              video.currentTime = Math.max(0, expectedPosition(snapshot));
              playSafely();
            }
          }
        });
      }
      video.addEventListener('click', function () {
        if (controller) togglePlay();
        else if (snapshot && snapshot.playing && video.paused) applySnapshot(snapshot, 'state', true);
      });
      if (ui.back) ui.back.addEventListener('click', function () { seekTo(video.currentTime - 10); });
      if (ui.fwd) ui.fwd.addEventListener('click', function () { seekTo(video.currentTime + 10); });
      if (ui.seek) {
        ui.seek.addEventListener('input', function () {
          seeking = true;
          ui.seek.style.setProperty('--seek-progress', (Number(ui.seek.max) > 0 ? Number(ui.seek.value) / Number(ui.seek.max) * 100 : 0) + '%');
          if (ui.cur) ui.cur.textContent = BOZ.fmtTime(parseFloat(ui.seek.value));
        });
        ui.seek.addEventListener('change', function () {
          seeking = false;
          seekTo(parseFloat(ui.seek.value));
        });
      }
      if (ui.volume) {
        ui.volume.addEventListener('input', function () {
          video.volume = parseFloat(ui.volume.value);
          video.muted = video.volume === 0;
          updateMuteIcon();
        });
      }
      if (ui.mute) {
        ui.mute.addEventListener('click', function () {
          video.muted = !video.muted;
          updateMuteIcon();
        });
      }
      if (ui.rate) {
        ui.rate.addEventListener('change', function () {
          const rate = parseFloat(ui.rate.value);
          if (!controller) return;
          video.playbackRate = rate;
          send('rate', { rate: rate });
        });
      }
      if (ui.subs) {
        ui.subs.addEventListener('change', function () {
          subtitlePreference = ui.subs.value === 'on';
          localStorage.setItem('boz_sub_enabled', subtitlePreference ? 'on' : 'off');
          setSubtitles(subtitlePreference && !!currentSubtitle);
        });
      }
      if (ui.full) ui.full.addEventListener('click', toggleFullscreen);

      document.addEventListener('keydown', function (event) {
        const target = event.target;
        const tag = target && target.tagName ? target.tagName : '';
        if (/INPUT|TEXTAREA|SELECT|BUTTON|A/.test(tag) || (target && target.isContentEditable)) return;
        if (event.key === ' ' || event.key === 'k') {
          if (controller) {
            event.preventDefault();
            togglePlay();
          }
        } else if (event.key === 'ArrowLeft' && controller) {
          event.preventDefault();
          seekTo(video.currentTime - 5);
        } else if (event.key === 'ArrowRight' && controller) {
          event.preventDefault();
          seekTo(video.currentTime + 5);
        } else if (event.key === 'm') {
          video.muted = !video.muted;
          updateMuteIcon();
        } else if (event.key === 'f') {
          toggleFullscreen();
        }
      });

      /* -------------------------------------------------- media events */
      video.addEventListener('loadedmetadata', function () {
        setLoading(false);
        if (ui.seek) ui.seek.max = String(video.duration || 0);
        updateTimes();
        if (snapshot) applySnapshot(snapshot, 'state', true);
      });
      let subRafId = 0;
      let subRvfcId = 0;
      const hasRvfc = typeof video.requestVideoFrameCallback === 'function';

      function stopSubSyncLoop() {
        if (subRafId) {
          try { cancelAnimationFrame(subRafId); } catch (e) {}
          subRafId = 0;
        }
        if (subRvfcId && typeof video.cancelVideoFrameCallback === 'function') {
          try { video.cancelVideoFrameCallback(subRvfcId); } catch (e) {}
          subRvfcId = 0;
        }
      }

      function tickSubOverlayRaf() {
        subRafId = 0;
        refreshSubOverlay();
        if (!video.paused && !video.ended) {
          subRafId = window.requestAnimationFrame(tickSubOverlayRaf);
        }
      }

      function tickSubOverlayRvfc(_now, metadata) {
        subRvfcId = 0;
        refreshSubOverlay(metadata && typeof metadata.mediaTime === 'number' ? metadata.mediaTime : undefined);
        if (!video.paused && !video.ended) {
          subRvfcId = video.requestVideoFrameCallback(tickSubOverlayRvfc);
        }
      }

      function startSubSyncLoop() {
        if (video.paused || video.ended) {
          refreshSubOverlay();
          return;
        }
        if (hasRvfc) {
          if (!subRvfcId) subRvfcId = video.requestVideoFrameCallback(tickSubOverlayRvfc);
        } else {
          if (!subRafId) subRafId = window.requestAnimationFrame(tickSubOverlayRaf);
        }
      }

      video.addEventListener('timeupdate', function () {
        // Frame callbacks use the presented frame's media time. Avoid replacing
        // it with a less precise currentTime while frames are being displayed.
        if (!hasRvfc || video.paused || video.seeking || !subRvfcId) refreshSubOverlay();
        if (!video.paused && !video.ended && !subRvfcId && !subRafId) startSubSyncLoop();
      });
      video.addEventListener('seeking', function () { refreshSubOverlay(); });
      video.addEventListener('seeked', function () {
        refreshSubOverlay();
        startSubSyncLoop();
      });
      video.addEventListener('ratechange', function () {
        refreshSubOverlay();
        startSubSyncLoop();
      });
      video.addEventListener('loadeddata', function () { refreshSubOverlay(); });
      video.addEventListener('canplay', function () {
        refreshSubOverlay();
        startSubSyncLoop();
      });
      video.addEventListener('play', function () {
        refreshSubOverlay();
        startSubSyncLoop();
      });
      video.addEventListener('playing', function () {
        refreshSubOverlay();
        startSubSyncLoop();
      });
      video.addEventListener('pause', function () {
        stopSubSyncLoop();
        refreshSubOverlay();
      });
      video.addEventListener('ended', function () {
        stopSubSyncLoop();
        refreshSubOverlay();
      });
      video.addEventListener('timeupdate', function () {
        if (!seeking) updateTimes();
      });
      video.addEventListener('waiting', function () { setLoading(true); });
      video.addEventListener('canplay', function () { setLoading(false); });
      video.addEventListener('canplay', function () {
        // The stream is ready (first load or after buffering): re-align with the room clock.
        if (snapshot && currentSource) applySnapshot(snapshot, 'state', true);
      });
      video.addEventListener('playing', function () {
        setLoading(false);
        hideBanner();
        updatePlayIcon();
      });
      video.addEventListener('play', updatePlayIcon);
      video.addEventListener('pause', updatePlayIcon);
      video.addEventListener('ended', updatePlayIcon);
      video.addEventListener('volumechange', updateMuteIcon);
      video.addEventListener('error', function () {
        setLoading(false);
        const err = video.error;
        const code = err ? err.code : 0;
        let key = 'js.video.load_error';
        if (code === 4) key = 'js.video.error_src';
        else if (code === 3) key = 'js.video.error_decode';
        else if (code === 2) key = 'js.video.error_network';
        if (!currentSource) return;
        showBanner(BOZ.t(key) + ' ' + BOZ.t('js.video.blocked_hint'), 'error');
      });

      /* -------------------------------------------------- source label */
      function updateSourceLabel(title, src) {
        const wrap = document.getElementById('roomSource');
        const name = document.getElementById('roomSourceName');
        if (!wrap || !name) return;
        const label = title || src || '';
        name.textContent = label;
        wrap.hidden = !label;
      }

      /* -------------------------------------------------- socket events */
      socket.on('room_state', function (state) {
        player.dataset.roomReady = 'true';
        controller = !!state.can_control;
        setControllerUI();
        const src = state.room.video_src || '';
        const sub = state.room.subtitle_src || '';
        updateSourceLabel(state.room.video_title, src);
        if (src !== currentSource) setSource(src, sub);
        else if (sub !== currentSubtitle) setSubtitleOnly(sub);
        applySnapshot(state.playback, 'state', true);
      });

      socket.on('room_updated', function (msg) {
        const room = msg.room || {};
        const src = room.video_src || '';
        const sub = room.subtitle_src || '';
        updateSourceLabel(room.video_title, src);
        if (src !== currentSource) setSource(src, sub);
        else if (sub !== currentSubtitle) setSubtitleOnly(sub);
        applySnapshot(msg.playback, 'state', true);
      });

      socket.on('playback_update', function (msg) {
        applySnapshot(msg.playback, msg.by_id === cfg.userId ? 'local' : msg.action, false);
      });

      socket.on('disconnect', function () {
        delete player.dataset.roomReady;
        controller = false;
        setControllerUI();
      });

      socket.on('room_error', function (msg) {
        const key = msg && msg.key ? msg.key : '';
        if (key === 'err.not_controller') {
          showBanner(BOZ.t(key), 'info');
          setTimeout(hideBanner, 3500);
        }
      });

      /* -------------------------------------------------- timers */
      // Guests correct large drift and gradually close smaller differences.
      setInterval(function () {
        if (controller || !snapshot || !currentSource || video.readyState < 2) return;
        if (!snapshot.playing || video.paused) return;
        const target = expectedPosition(snapshot);
        const drift = target - video.currentTime;
        recordSample(syncStats.driftMs, Math.round(drift * 1000));
        if (Math.abs(drift) > DRIFT_GUEST) {
          video.currentTime = Math.max(0, target);
          video.playbackRate = snapshot.rate;
          syncStats.seeks++;
        } else {
          // Small drift: proportional rate correction (capped at +/-4%) removes the error gradually
          // and invisibly. Errors under 30 ms are left alone to avoid rate jitter.
          const adjust = Math.abs(drift) < 0.03 ? 0 : Math.max(-0.04, Math.min(0.04, drift * 0.25));
          const rate = snapshot.rate * (1 + adjust);
          if (Math.abs(video.playbackRate - rate) > 0.002) {
            video.playbackRate = rate;
            syncStats.rateCorrections++;
          }
        }
      }, 1000);

      // Clock sync: five quick probes whenever the socket (re)connects, then a refresh every 30 s.
      function startClockSync() {
        for (let i = 0; i < 5; i++) setTimeout(probeClock, i * 150);
      }
      socket.on('connect', startClockSync);
      if (socket.connected) startClockSync();
      setInterval(probeClock, 30000);

      // Refresh the authoritative clock after reconnects or missed updates.
      setInterval(function () {
        if (!controller && currentSource && socket.connected) socket.emit('playback_state');
      }, 10000);

      /* -------------------------------------------------- initial state */
      BOZ.player = {
        setSource: setSource,
        setSubtitle: function (subtitle) {
          if ((subtitle || '') !== currentSubtitle || !parsedCues.length) {
            setSubtitleOnly(subtitle || '');
          }
        },
        refreshSubtitles: function () { lastSubText = null; refreshSubOverlay(); },
      };
      setControllerUI();
      updateMuteIcon();
      if (initialSrc) setSource(initialSrc, initialSub);
      else setEmpty(true);
      setSubtitles(!!currentSubtitle);
    },
  };
})();
