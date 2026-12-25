/* BOZFILM - shared browser helpers. No secrets or API keys live in the browser. */
(function () {
  'use strict';

  const BOZ = (window.BOZ = window.BOZ || {});
  const cfg = window.BOZ_CONFIG || {};
  const dict = cfg.i18n || {};

  BOZ.lang = cfg.lang || 'fa';
  BOZ.authenticated = !!cfg.authenticated;

  /** Translate a key sent by the server. Accept both a scalar and the legacy { p: value } shape. */
  BOZ.t = function (key, param) {
    let text = dict[key] || key;
    let value = param;
    if (param && typeof param === 'object' && Object.prototype.hasOwnProperty.call(param, 'p')) {
      value = param.p;
    }
    if (value !== undefined && value !== null) {
      text = text.split('{p}').join(String(value));
    }
    return text;
  };

  BOZ.csrf = function () {
    if (cfg.csrf) return cfg.csrf;
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.content : '';
  };

  /** Small DOM builder that never uses innerHTML for user data. */
  BOZ.el = function (tag, props, children) {
    const node = document.createElement(tag);
    if (props) {
      Object.keys(props).forEach(function (key) {
        const value = props[key];
        if (value === undefined || value === null) return;
        if (key === 'class') node.className = value;
        else if (key === 'text') node.textContent = value;
        else node.setAttribute(key, value);
      });
    }
    (children || []).forEach(function (child) {
      if (child === null || child === undefined) return;
      node.appendChild(typeof child === 'string' ? document.createTextNode(child) : child);
    });
    return node;
  };

  BOZ.fmtTime = function (seconds) {
    if (!isFinite(seconds) || seconds < 0) seconds = 0;
    const total = Math.floor(seconds);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    const pad = function (n) { return String(n).padStart(2, '0'); };
    return h ? h + ':' + pad(m) + ':' + pad(s) : m + ':' + pad(s);
  };

  BOZ.toast = function (message, type) {
    const root = document.getElementById('toastRoot');
    if (!root || !message) return;
    const el = BOZ.el('div', { class: 'toast toast-' + (type || 'info'), role: 'status', text: message });
    root.appendChild(el);
    while (root.children.length > 4) root.removeChild(root.firstChild);
    setTimeout(function () {
      el.classList.add('is-leaving');
      setTimeout(function () { el.remove(); }, 320);
    }, 3800);
  };

  BOZ.copy = async function (text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (err) {
      /* fall back below */
    }
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (err) { ok = false; }
    area.remove();
    return ok;
  };

  /** POST to a BOZFILM endpoint with CSRF protection. Resolves to {ok, message, data}. */
  BOZ.post = async function (url, data) {
    const body = data instanceof FormData ? data : new URLSearchParams(data || {});
    try {
      const response = await fetch(url, {
        method: 'POST',
        body: body,
        credentials: 'same-origin',
        headers: {
          'X-Requested-With': 'fetch',
          'X-CSRFToken': BOZ.csrf(),
          'Accept': 'application/json',
        },
      });
      let payload = {};
      try { payload = await response.json(); } catch (err) { payload = {}; }
      const ok = response.ok && payload.ok !== false;
      return {
        ok: ok,
        status: response.status,
        message: payload.message || (ok ? '' : BOZ.t('js.common.network_error')),
        data: payload,
      };
    } catch (err) {
      return { ok: false, status: 0, message: BOZ.t('js.common.network_error'), data: {} };
    }
  };

  /** One shared Socket.IO connection per page. */
  BOZ.getSocket = function () {
    if (BOZ._socket) return BOZ._socket;
    if (typeof window.io !== 'function') {
      BOZ.toast(BOZ.t('js.common.network_error'), 'error');
      return null;
    }
    BOZ._socket = window.io({
      transports: ['polling', 'websocket'],
      reconnectionDelay: 800,
      reconnectionDelayMax: 5000,
    });
    return BOZ._socket;
  };

  /* ------------------------------------------------------------------ modals */
  BOZ.openModal = function (id) {
    const modal = document.getElementById(id);
    if (!modal) return;
    modal.classList.add('is-open');
    const focusable = modal.querySelector('input:not([type="hidden"]), textarea, select, button');
    if (focusable) setTimeout(function () { focusable.focus(); }, 60);
  };

  BOZ.closeModal = function (modal) {
    if (modal) modal.classList.remove('is-open');
  };

  document.addEventListener('click', function (event) {
    const target = event.target;

    const opener = target.closest('[data-modal-open]');
    if (opener) {
      event.preventDefault();
      BOZ.openModal(opener.getAttribute('data-modal-open'));
      return;
    }

    const closer = target.closest('[data-modal-close]');
    if (closer) {
      BOZ.closeModal(closer.closest('.modal'));
      return;
    }

    if (target.classList && target.classList.contains('modal')) {
      BOZ.closeModal(target);
      return;
    }

    const copyBtn = target.closest('[data-copy]');
    if (copyBtn) {
      event.preventDefault();
      const text = copyBtn.getAttribute('data-copy');
      BOZ.copy(text).then(function (ok) {
        BOZ.toast(
          ok ? (copyBtn.dataset.copyDone || BOZ.t('js.room.copied')) : (copyBtn.dataset.copyFail || BOZ.t('js.common.copy_failed')),
          ok ? 'success' : 'error'
        );
      });
      return;
    }

    const dismiss = target.closest('[data-dismiss]');
    if (dismiss) {
      const flash = dismiss.closest('.flash');
      if (flash) flash.remove();
      return;
    }

    const navToggle = target.closest('[data-nav-toggle]');
    if (navToggle) {
      const topbar = document.querySelector('[data-topbar]');
      if (topbar) {
        const open = topbar.classList.toggle('is-open');
        navToggle.setAttribute('aria-expanded', String(open));
      }
    }
  });

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') {
      document.querySelectorAll('.modal.is-open').forEach(BOZ.closeModal);
    }
  });

  /* ------------------------------------------------------------------ forms */
  document.addEventListener('submit', async function (event) {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;

    const confirmText = form.getAttribute('data-confirm');
    if (confirmText && !window.confirm(confirmText)) {
      event.preventDefault();
      return;
    }

    if (form.hasAttribute('data-ajax')) {
      event.preventDefault();
      const submitBtn = form.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      const result = await BOZ.post(form.action, new FormData(form));
      if (submitBtn) submitBtn.disabled = false;
      BOZ.toast(result.message, result.ok ? 'success' : 'error');
      if (result.ok && form.querySelector('input[name="username"]')) form.reset();
      document.dispatchEvent(new CustomEvent('boz:ajax-done', { detail: { form: form, result: result } }));
    }
  });

  /* ------------------------------------------------------------------ startup */
  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('[data-open-on-load]').forEach(function (el) {
      BOZ.openModal(el.getAttribute('data-open-on-load'));
    });
    document.querySelectorAll('[data-flash-stack] .flash').forEach(function (el, index) {
      setTimeout(function () {
        el.style.transition = 'opacity 0.4s';
        el.style.opacity = '0';
        setTimeout(function () { el.remove(); }, 420);
      }, 6500 + index * 300);
    });
  });
})();
