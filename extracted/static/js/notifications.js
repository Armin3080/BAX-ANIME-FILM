/* Notification panel filters and actions. */
(function () {
  var menu = document.querySelector('.notif-menu');
  if (!menu) return;
  var tabs = menu.querySelector('.notif-tabs');
  var results = menu.querySelector('.notif-results');
  var view = 'all';
  var sequence = 0;
  async function refresh() {
    if (!tabs || !results) return;
    var current = ++sequence;
    try {
      var url = new URL(tabs.dataset.panelUrl, window.location.origin);
      url.searchParams.set('view', view);
      var response = await fetch(url, { credentials: 'same-origin' });
      if (!response.ok) throw new Error('Request failed');
      var html = await response.text();
      if (current === sequence) results.innerHTML = html;
    } catch (error) {
      if (current === sequence) results.setAttribute('aria-busy', 'false');
    }
  }
  if (tabs) tabs.addEventListener('click', function (event) {
    var button = event.target.closest('[data-notif-view]');
    if (!button) return;
    view = button.dataset.notifView;
    tabs.querySelectorAll('button').forEach(function (item) {
      item.setAttribute('aria-pressed', String(item === button));
    });
    refresh();
  });
  menu.addEventListener('submit', async function (event) {
    var form = event.target.closest('[data-notif-action]');
    if (!form) return;
    event.preventDefault();
    event.stopPropagation();
    if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) return;
    var button = form.querySelector('button');
    button.disabled = true;
    try {
      var response = await fetch(form.action, {
        method: 'POST', body: new FormData(form), credentials: 'same-origin',
        headers: { 'X-Requested-With': 'fetch' }
      });
      if (!response.ok || !(await response.json()).ok) throw new Error('Request failed');
      menu.querySelectorAll('.notif-action').forEach(function (item) { item.disabled = false; });
      var read = menu.querySelector('form[action$="/notifications/read"] button');
      if (read) read.disabled = true;
      var badge = menu.querySelector('.bell-count');
      if (badge) badge.remove();
      await refresh();
    } catch (error) {
      button.disabled = false;
    }
  });
  document.addEventListener('click', function (event) {
    if (menu.open && !menu.contains(event.target)) menu.open = false;
  });
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && menu.open) {
      menu.open = false;
      menu.querySelector('summary').focus();
    }
  });
})();
