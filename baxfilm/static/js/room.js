/* BOZFILM room orchestration: joins the realtime room, renders participants and
 * host actions, handles reconnects, invitations, role changes and room closure. */
(function () {
  'use strict';

  const BOZ = (window.BOZ = window.BOZ || {});
  const cfg = window.BOZ_ROOM;
  if (!cfg) return;

  function inviteOnCurrentSite(path) {
    const url = new URL(path, window.location.origin);
    return window.location.origin + url.pathname + url.search + url.hash;
  }
  cfg.inviteUrl = inviteOnCurrentSite(cfg.inviteUrl);
  const inviteInput = document.getElementById('inviteUrl');
  if (inviteInput) inviteInput.value = cfg.inviteUrl;
  document.querySelectorAll('[data-invite-copy]').forEach(function (button) {
    button.setAttribute('data-copy', cfg.inviteUrl);
  });

  function init() {
    const socket = BOZ.getSocket();
    if (!socket) return;

    const voice = BOZ.voice.init(socket, cfg);
    BOZ.chat.init(socket, cfg);
    BOZ.video.init(socket, cfg);

    const connEl = document.getElementById('connState');
    const countEl = document.getElementById('roomCount');
    const peopleCountEl = document.getElementById('peopleCount');
    const listEl = document.getElementById('participantList');
    const titleEl = document.querySelector('.room-title h1');

    let lastRole = cfg.role || null;

    function setConn(state, label) {
      if (!connEl) return;
      connEl.setAttribute('data-state', state);
      connEl.textContent = label;
    }

    /* ------------------------------------------------------------ tabs */
    const tabs = document.querySelectorAll('.tab[data-tab]');
    tabs.forEach(function (tab) {
      tab.addEventListener('click', function () {
        const name = tab.getAttribute('data-tab');
        tabs.forEach(function (other) {
          const on = other === tab;
          other.classList.toggle('is-active', on);
          other.setAttribute('aria-selected', String(on));
        });
        document.querySelectorAll('.tab-panel').forEach(function (panel) {
          panel.classList.toggle('is-active', panel.getAttribute('data-panel') === name);
        });
      });
    });

    /* ------------------------------------------------------------ player overlay pills */
    function openTab(name) {
      const tab = document.querySelector('.tab[data-tab="' + name + '"]');
      if (tab) tab.click();
    }
    const btnTrouble = document.getElementById('btnVoiceTroubleshoot');
    if (btnTrouble) btnTrouble.addEventListener('click', function () { openTab('voice'); });
    const btnBlanket = document.getElementById('btnJoinBlanket');
    if (btnBlanket) {
      btnBlanket.addEventListener('click', function () {
        openTab('voice');
        const join = document.getElementById('btnVoiceJoin');
        if (join && !join.hidden) join.click();
      });
    }

    /* ------------------------------------------------------------ actions */
    async function runAction(url, data, confirmKey) {
      if (confirmKey && !window.confirm(BOZ.t(confirmKey))) return;
      const result = await BOZ.post(url, data);
      BOZ.toast(result.message || BOZ.t('js.common.network_error'), result.ok ? 'success' : 'error');
    }

    function actionButton(labelKey, classes, handler) {
      const button = BOZ.el('button', { type: 'button', class: 'btn btn-xs ' + classes, text: BOZ.t(labelKey) });
      button.addEventListener('click', handler);
      return button;
    }

    /* ------------------------------------------------------------ participants */
    function renderParticipant(person) {
      const isMe = person.user_id === cfg.userId;
      const roleBadgeClass = person.role === 'owner' ? 'badge-host' : person.role === 'moderator' ? 'badge-mod' : '';
      const dot = BOZ.el('span', {
        class: 'status-dot status-' + (person.online ? 'online' : 'offline'),
        title: BOZ.t(person.online ? 'js.people.online' : 'js.people.offline'),
      });
      const name = person.name + (isMe ? ' · ' + BOZ.t('js.people.you') : '');
      const info = BOZ.el('div', { class: 'person-info' }, [
        BOZ.el('span', { class: 'person-name', text: name }),
        BOZ.el('span', { class: 'person-role', text: '@' + person.username }),
      ]);
      const badges = [BOZ.el('span', { class: 'badge ' + roleBadgeClass, text: BOZ.t('role.' + person.role) })];
      if (person.in_voice) badges.push(BOZ.el('span', { class: 'badge', text: '🎙 ' + BOZ.t('js.people.voice') }));
      const row = BOZ.el('li', { class: 'person' }, [
        BOZ.el('img', { src: person.avatar || cfg.defaultAvatar, alt: '' }),
        info,
        dot,
      ].concat(badges));

      const canManage = cfg.isController && !isMe && person.role !== 'owner';
      if (canManage && (cfg.isOwner || person.role === 'member')) {
        const actions = BOZ.el('div', { class: 'person-actions' });
        if (cfg.isOwner) {
          const promoteKey = person.role === 'moderator' ? 'js.people.remove_mod' : 'js.people.make_mod';
          actions.appendChild(actionButton(promoteKey, 'btn-ghost', function () {
            runAction(cfg.base + '/participants/' + person.user_id + '/role', { role: person.role === 'moderator' ? 'member' : 'moderator' }, 'js.common.confirm_role');
          }));
          actions.appendChild(actionButton('js.people.transfer', 'btn-ghost', function () {
            runAction(cfg.base + '/transfer', { user_id: person.user_id }, 'js.common.confirm_transfer');
          }));
        }
        actions.appendChild(actionButton('js.people.kick', 'btn-danger', function () {
          runAction(cfg.base + '/participants/' + person.user_id + '/kick', {}, 'js.common.confirm_kick');
        }));
        row.appendChild(actions);
      }
      return row;
    }

    function renderParticipants(list) {
      if (!listEl) return;
      listEl.textContent = '';
      const online = list.filter(function (p) { return p.online; }).length;
      if (countEl) countEl.textContent = BOZ.t('js.room.live_count', online);
      if (peopleCountEl) peopleCountEl.textContent = String(list.length);
      if (!list.length) {
        listEl.appendChild(BOZ.el('li', { class: 'empty-line', text: BOZ.t('js.people.empty') }));
        return;
      }
      list.forEach(function (person) { listEl.appendChild(renderParticipant(person)); });
    }

    function applyParticipants(list) {
      const me = list.find(function (p) { return p.user_id === cfg.userId; });
      const newRole = me ? me.role : null;
      if (newRole && lastRole && newRole !== lastRole) {
        lastRole = newRole;
        BOZ.toast(BOZ.t('js.room.role_changed'), 'info');
        setTimeout(function () { window.location.reload(); }, 1400);
        return;
      }
      if (newRole) lastRole = newRole;
      renderParticipants(list);
    }

    /* ------------------------------------------------------------ connection */
    socket.on('connect', function () {
      setConn('connected', BOZ.t('js.voice.connected'));
      socket.emit('room_join', { code: cfg.code });
      if (voice) voice.resume();
    });

    socket.on('disconnect', function (reason) {
      // Server- or client-initiated closes will not reconnect on their own: show a distinct state.
      const final = reason === 'io server disconnect' || reason === 'io client disconnect';
      if (final) setConn('disconnected', BOZ.t('js.room.disconnected'));
      else setConn('reconnecting', BOZ.t('js.voice.reconnecting'));
      if (voice) voice.onDisconnect();
    });

    socket.io.on('reconnect_attempt', function () {
      setConn('reconnecting', BOZ.t('js.room.reconnecting'));
    });
    socket.io.on('reconnect_failed', function () {
      setConn('failed', BOZ.t('js.room.connect_failed'));
    });

    socket.on('room_state', function (state) {
      applyParticipants(state.participants || []);
      lastRole = state.role || lastRole;
    });

    socket.on('participants', function (payload) {
      applyParticipants(payload.participants || []);
    });

    socket.on('room_updated', function (payload) {
      const room = payload.room || {};
      if (titleEl && room.name) titleEl.textContent = room.name;
      if (room.name) document.title = room.name + ' · BAXFILM';
    });

    socket.on('room_closed', function () {
      BOZ.toast(BOZ.t('js.room.closed'), 'warning');
      setTimeout(function () { window.location.href = cfg.listUrl; }, 1600);
    });

    socket.on('kicked', function (payload) {
      if (payload && payload.user_id === cfg.userId) {
        BOZ.toast(BOZ.t('js.room.kicked'), 'warning');
        setTimeout(function () { window.location.href = cfg.listUrl; }, 1400);
      }
    });

    socket.on('room_error', function (payload) {
      if (payload && payload.key && payload.key !== 'err.rate_limited') {
        BOZ.toast(BOZ.t(payload.key), 'error');
      }
      if (payload && payload.key === 'err.room_closed') {
        setTimeout(function () { window.location.href = cfg.listUrl; }, 1600);
      }
    });

    /* ------------------------------------------------------------ AJAX forms */
    document.addEventListener('boz:ajax-done', function (event) {
      const result = event.detail && event.detail.result;
      if (!result || !result.ok || !result.data) return;
      if (result.data.invite_url) {
        const inviteUrl = inviteOnCurrentSite(result.data.invite_url);
        const input = document.getElementById('inviteUrl');
        if (input) input.value = inviteUrl;
        document.querySelectorAll('[data-invite-copy]').forEach(function (btn) {
          if (btn.getAttribute('data-copy') !== cfg.inviteUrl) return;
          btn.setAttribute('data-copy', inviteUrl);
        });
        cfg.inviteUrl = inviteUrl;
      }
    });

    setConn('connecting', BOZ.t('js.voice.connecting'));
  }

  init();
})();
