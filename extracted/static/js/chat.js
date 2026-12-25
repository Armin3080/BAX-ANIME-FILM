/* BAXFILM room chat: text messages, emoji and timeline reactions.
   Emoji images load on first use, incoming messages are rendered in batches,
   and clicks are handled by delegation. */
(function () {
  'use strict';

  const BOZ = (window.BOZ = window.BOZ || {});
  const MAX_NODES = 300;
  const MAX_LENGTH = 500;
  const MAX_FLOATS = 24;
  const REACTION_COOLDOWN = 650;
  const REACTION_KINDS = ['clap', 'gasp', 'laugh', 'tear', 'fear'];
  const EMOJI_SETS = ['twemoji', 'openmoji', 'openmoji-line'];
  const EMOJI_RE = /\p{Extended_Pictographic}(?:\uFE0F|\u200D\p{Extended_Pictographic}|\p{Emoji_Modifier})*/gu;
  const EMOJI_TEST = /\p{Extended_Pictographic}/u;
  const STYLE_KEY = 'boz.emojiSet';

  const emoji = { catalog: null, sets: {}, style: 'twemoji', loading: null, listeners: [] };

  function loadEmoji() {
    if (emoji.loading) return emoji.loading;
    try {
      const stored = localStorage.getItem(STYLE_KEY);
      if (stored && EMOJI_SETS.indexOf(stored) !== -1) emoji.style = stored;
    } catch (e) { /* private mode */ }
    emoji.loading = fetch('/static/emoji/catalog.json', { credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (catalog) {
        emoji.catalog = catalog;
        return Promise.all(EMOJI_SETS.map(function (id) {
          return fetch('/static/emoji/' + id + '/manifest.json', { credentials: 'same-origin' })
            .then(function (r) { return r.json(); })
            .then(function (m) { emoji.sets[id] = { id: id, label: m.label, keys: new Set(m.keys) }; });
        }));
      })
      .then(function () { emoji.listeners.forEach(function (fn) { fn(); }); })
      .catch(function () { emoji.loading = null; });
    return emoji.loading;
  }

  function currentSet() { return emoji.sets[emoji.style] || null; }

  function setStyle(id) {
    if (EMOJI_SETS.indexOf(id) === -1) return;
    emoji.style = id;
    try { localStorage.setItem(STYLE_KEY, id); } catch (e) { /* private mode */ }
    emoji.listeners.forEach(function (fn) { fn(); });
  }

  function keyOf(text) {
    return Array.from(text).map(function (c) { return c.codePointAt(0).toString(16); })
      .filter(function (h) { return h !== 'fe0f'; }).join('-');
  }

  function clock(seconds) {
    const total = Math.max(0, Math.floor(Number(seconds) || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    const pad = function (n) { return String(n).padStart(2, '0'); };
    return h ? h + ':' + pad(m) + ':' + pad(s) : m + ':' + pad(s);
  }

  /* Fixed markup only: kind is checked against REACTION_KINDS before it gets here. */
  function markNode(kind) {
    const template = document.createElement('template');
    template.innerHTML = '<svg class="ic reaction-ic" aria-hidden="true"><use href="#m-' + kind + '"/></svg>';
    return template.content.firstElementChild;
  }

  /* Writes text into el. Emoji become images in the active set once that set is loaded. */
  function paintText(el, text) {
    el.dataset.raw = text;
    el.classList.toggle('has-emoji', EMOJI_TEST.test(text));
    el.textContent = '';
    const set = currentSet();
    if (!set || !EMOJI_TEST.test(text)) {
      el.appendChild(document.createTextNode(text));
      if (EMOJI_TEST.test(text) && !emoji.loading) loadEmoji();
      return;
    }
    const frag = document.createDocumentFragment();
    let last = 0;
    text.replace(EMOJI_RE, function (match, offset) {
      if (offset > last) frag.appendChild(document.createTextNode(text.slice(last, offset)));
      const key = keyOf(match);
      if (set.keys.has(key)) {
        const img = document.createElement('img');
        img.className = 'emo';
        img.alt = match;
        img.src = '/static/emoji/' + set.id + '/' + key + '.svg';
        img.loading = 'lazy';
        frag.appendChild(img);
      } else {
        frag.appendChild(document.createTextNode(match));
      }
      last = offset + match.length;
      return match;
    });
    if (last < text.length) frag.appendChild(document.createTextNode(text.slice(last)));
    el.appendChild(frag);
  }

  function repaintEmoji() {
    document.querySelectorAll('.msg-text.has-emoji').forEach(function (el) {
      paintText(el, el.dataset.raw || '');
    });
  }
  emoji.listeners.push(repaintEmoji);

  function floatReaction(kind) {
    const host = document.getElementById('reactionLayer');
    if (!host) return;
    if (host.childElementCount >= MAX_FLOATS) host.firstElementChild.remove();
    const float = document.createElement('span');
    float.className = 'reaction-float kind-' + kind;
    float.style.left = (12 + Math.random() * 72).toFixed(1) + '%';
    float.appendChild(markNode(kind));
    float.addEventListener('animationend', function () { float.remove(); });
    host.appendChild(float);
  }

  BOZ.chat = {
    init: function (socket, cfg) {
      const log = document.getElementById('chatLog');
      const form = document.getElementById('chatForm');
      const input = document.getElementById('chatInput');
      const counter = document.getElementById('chatCounter');
      if (!log || !form || !input) return;

      const emojiBtn = document.getElementById('btnEmoji');
      const emojiPanel = document.getElementById('emojiPanel');
      const reactionButtons = document.querySelectorAll('[data-reaction]');

      let stickToBottom = true;
      let placeholderNode = null;
      let cooling = false;
      let queue = [];
      let frameScheduled = false;

      input.setAttribute('placeholder', BOZ.t('js.chat.placeholder'));

      /* ---------- message rendering */
      function updateCounter() {
        if (counter) counter.textContent = input.value.length + '/' + MAX_LENGTH;
      }
      function showEmptyState() {
        if (placeholderNode) return;
        placeholderNode = BOZ.el('div', { class: 'empty-line', text: BOZ.t('js.chat.empty') });
        log.appendChild(placeholderNode);
      }
      function hideEmptyState() {
        if (placeholderNode) {
          placeholderNode.remove();
          placeholderNode = null;
        }
      }
      function buildSystem(message) {
        return BOZ.el('div', { class: 'msg is-system' }, [
          BOZ.el('div', { class: 'msg-system', text: BOZ.t(message.content, message.param) }),
        ]);
      }
      function buildUser(message) {
        const mine = message.user_id === cfg.userId;
        const avatar = BOZ.el('img', {
          src: message.avatar || cfg.defaultAvatar,
          alt: '',
          width: '32',
          height: '32',
          loading: 'lazy',
        });
        const meta = BOZ.el('div', { class: 'msg-meta' }, [
          BOZ.el('strong', { text: message.username || '—' }),
          BOZ.el('time', { text: message.time || '' }),
        ]);
        const content = BOZ.el('p', { class: 'msg-text' });
        paintText(content, message.content || '');
        const body = BOZ.el('div', { class: 'msg-body' }, [meta, content]);
        return BOZ.el('div', { class: 'msg' + (mine ? ' is-mine' : '') }, [avatar, body]);
      }
      function buildReaction(data) {
        const label = BOZ.el('span', { class: 'reaction-label', text: (data.username || '—') + ' · ' + clock(data.t) });
        const chip = BOZ.el('span', { class: 'reaction-chip kind-' + data.kind, title: BOZ.t('reaction.' + data.kind) }, [
          markNode(data.kind),
          label,
        ]);
        return BOZ.el('div', { class: 'msg is-reaction' }, [chip]);
      }
      function nodeFor(message) {
        if (message.kind === 'system') return buildSystem(message);
        if (message.kind === 'user') return buildUser(message);
        return null;
      }

      /* Live messages are queued and inserted once per animation frame. */
      function flush() {
        frameScheduled = false;
        if (!queue.length) return;
        hideEmptyState();
        const frag = document.createDocumentFragment();
        queue.forEach(function (node) { frag.appendChild(node); });
        queue = [];
        log.appendChild(frag);
        while (log.children.length > MAX_NODES) log.removeChild(log.firstChild);
        if (stickToBottom) log.scrollTop = log.scrollHeight;
      }
      function enqueue(node) {
        if (!node) return;
        queue.push(node);
        if (!frameScheduled) {
          frameScheduled = true;
          requestAnimationFrame(flush);
        }
      }
      function renderHistory(messages) {
        queue = [];
        log.textContent = '';
        placeholderNode = null;
        const frag = document.createDocumentFragment();
        (messages || []).forEach(function (message) {
          const node = nodeFor(message);
          if (node) frag.appendChild(node);
        });
        if (!frag.childNodes.length) {
          showEmptyState();
          return;
        }
        log.appendChild(frag);
        log.scrollTop = log.scrollHeight;
      }

      /* ---------- emoji picker */
      function insertAtCursor(text) {
        const start = input.selectionStart == null ? input.value.length : input.selectionStart;
        const end = input.selectionEnd == null ? start : input.selectionEnd;
        input.value = (input.value.slice(0, start) + text + input.value.slice(end)).slice(0, MAX_LENGTH);
        input.focus();
        updateCounter();
      }
      function note(container, text) {
        const p = document.createElement('p');
        p.className = 'emoji-note';
        p.textContent = text;
        container.replaceChildren(p);
      }
      function buildEmojiPanel() {
        if (!emoji.catalog) return note(emojiPanel, BOZ.t('js.common.loading'));
        const set = currentSet();
        const frag = document.createDocumentFragment();
        const chips = document.createElement('div');
        chips.className = 'style-chips';
        EMOJI_SETS.forEach(function (id) {
          const s = emoji.sets[id];
          if (!s) return;
          const b = document.createElement('button');
          b.type = 'button';
          b.className = 'style-chip' + (id === emoji.style ? ' is-active' : '');
          b.dataset.set = id;
          b.title = BOZ.t('js.chat.emoji_style');
          b.textContent = s.label;
          chips.appendChild(b);
        });
        frag.appendChild(chips);
        const grid = document.createElement('div');
        grid.className = 'emoji-grid';
        emoji.catalog.forEach(function (item) {
          const b = document.createElement('button');
          b.type = 'button';
          b.className = 'emoji-btn';
          b.dataset.char = item.char;
          b.setAttribute('aria-label', item.char);
          if (set && set.keys.has(item.key)) {
            const img = document.createElement('img');
            img.src = '/static/emoji/' + set.id + '/' + item.key + '.svg';
            img.alt = '';
            img.loading = 'lazy';
            b.appendChild(img);
          } else {
            b.textContent = item.char;
          }
          grid.appendChild(b);
        });
        frag.appendChild(grid);
        emojiPanel.replaceChildren(frag);
      }
      emoji.listeners.push(function () { if (!emojiPanel.hidden) buildEmojiPanel(); });
      emojiPanel.addEventListener('click', function (event) {
        const chip = event.target.closest('.style-chip');
        if (chip) return setStyle(chip.dataset.set);
        const btn = event.target.closest('.emoji-btn');
        if (btn) insertAtCursor(btn.dataset.char);
      });
      function closeEmoji() {
        if (emojiPanel) emojiPanel.hidden = true;
        if (emojiBtn) emojiBtn.setAttribute('aria-expanded', 'false');
      }
      if (emojiBtn) {
        emojiBtn.addEventListener('click', function () {
          const open = emojiPanel.hidden;
          closeEmoji();
          if (!open) return;
          emojiPanel.hidden = false;
          emojiBtn.setAttribute('aria-expanded', 'true');
          loadEmoji().then(buildEmojiPanel);
        });
      }
      document.addEventListener('click', function (event) {
        if (!event.target.closest('.chat-pop, #btnEmoji')) closeEmoji();
      });
      document.addEventListener('keydown', function (event) {
        if (event.key === 'Escape') closeEmoji();
      });

      /* ---------- sending */
      function currentPosition() {
        const video = document.getElementById('bozVideo');
        return video && Number.isFinite(video.currentTime) ? video.currentTime : 0;
      }
      reactionButtons.forEach(function (button) {
        button.addEventListener('click', function () {
          const kind = button.getAttribute('data-reaction');
          if (cooling || REACTION_KINDS.indexOf(kind) === -1) return;
          cooling = true;
          button.classList.add('is-sent');
          socket.emit('reaction', { kind: kind, t: Math.round(currentPosition() * 10) / 10 });
          setTimeout(function () {
            cooling = false;
            button.classList.remove('is-sent');
          }, REACTION_COOLDOWN);
        });
      });
      log.addEventListener('scroll', function () {
        stickToBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 48;
      }, { passive: true });
      input.addEventListener('input', updateCounter);
      form.addEventListener('submit', function (event) {
        event.preventDefault();
        const text = input.value.trim();
        if (!text) return;
        if (text.length > MAX_LENGTH) {
          BOZ.toast(BOZ.t('err.message_too_long'), 'error');
          return;
        }
        socket.emit('chat_send', { text: text });
        input.value = '';
        updateCounter();
        stickToBottom = true;
      });

      /* ---------- socket */
      socket.on('room_state', function (state) { renderHistory(state.messages || []); });
      socket.on('chat_message', function (data) {
        if (data && data.message) enqueue(nodeFor(data.message));
      });
      socket.on('reaction', function (data) {
        if (!data || REACTION_KINDS.indexOf(data.kind) === -1) return;
        floatReaction(data.kind);
        enqueue(buildReaction(data));
      });
      socket.on('chat_error', function (data) {
        BOZ.toast(BOZ.t(data && data.key ? data.key : 'js.chat.sent_failed'), 'error');
      });

      updateCounter();
      showEmptyState();
    },
  };
})();
