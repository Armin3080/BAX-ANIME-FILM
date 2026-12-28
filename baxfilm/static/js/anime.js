/* BOZFILM anime catalogue: spotlight, trending, popular, recent and live search (real API data only). */
(function () {
  'use strict';

  const BOZ = window.BOZ || {};
  const T = function (key, p) { return typeof BOZ.t === 'function' ? BOZ.t(key, p) : key; };
  const SEARCH_DEBOUNCE = 350;
  const state = { query: '', page: 1, hasNext: false, token: 0 };

  function getJSON(url) {
    return fetch(url, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (r) { return r.json().catch(function () { return { ok: false, message: T('err.anime_bad_response') }; }); })
      .catch(function () { return { ok: false, message: T('err.anime_unreachable') }; });
  }

  function showError(message) {
    const box = document.getElementById('animeError');
    box.textContent = message || '';
    box.hidden = !message;
  }

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null && text !== '') node.textContent = text;
    return node;
  }

  function safeImage(url, cls) {
    if (typeof url !== 'string' || url.indexOf('https://') !== 0) return null;
    const img = document.createElement('img');
    img.src = url;
    img.alt = '';
    img.loading = 'lazy';
    img.decoding = 'async';
    if (cls) img.className = cls;
    return img;
  }

  const STATUS_KEYS = {
    RELEASING: 'js.anime.status_RELEASING',
    FINISHED: 'js.anime.status_FINISHED',
    NOT_YET_RELEASED: 'js.anime.status_NOT_YET_RELEASED',
    CANCELLED: 'js.anime.status_CANCELLED',
    HIATUS: 'js.anime.status_HIATUS',
  };

  function statusLabel(status) {
    return STATUS_KEYS[status] ? T(STATUS_KEYS[status]) : (status || '');
  }

  function card(item) {
    const titles = item.titles || {};
    const display = titles.display || titles.romaji || titles.native || '?';
    const link = document.createElement('a');
    link.className = 'anime-card';
    link.href = item.id ? '/anime/' + item.id : '#';
    const media = el('div', 'anime-card-media');
    const img = safeImage(item.cover);
    if (img) media.appendChild(img);
    else media.appendChild(el('div', 'anime-card-fallback', display.charAt(0)));
    if (item.score != null) media.appendChild(el('span', 'anime-score', String(item.score)));
    link.appendChild(media);

    const body = el('div', 'anime-card-body');
    body.appendChild(el('h3', 'anime-card-title', display));
    const native = titles.native;
    if (native && native !== display) body.appendChild(el('p', 'anime-card-native', native));
    const meta = el('p', 'anime-card-meta');
    const parts = [];
    if (item.year) parts.push(String(item.year));
    if (item.format) parts.push(item.format);
    if (item.episodes != null) parts.push(T('js.anime.episode_count') + ' ' + item.episodes);
    meta.textContent = parts.join(' · ');
    body.appendChild(meta);
    const status = statusLabel(item.status);
    if (status) body.appendChild(el('span', 'chip', status));
    link.appendChild(body);
    return link;
  }

  function paintRow(id, result, retry) {
    const track = document.getElementById(id);
    if (!track) return;
    track.textContent = '';
    if (!result.ok) {
      track.appendChild(el('p', 'anime-row-error muted', result.message));
      const retryButton = document.createElement('button');
      retryButton.type = 'button';
      retryButton.className = 'btn btn-ghost btn-sm';
      retryButton.textContent = T('js.anime.retry');
      retryButton.addEventListener('click', retry);
      track.appendChild(retryButton);
      return;
    }
    const data = result.data || {};
    if (result.stale || data.stale) track.appendChild(el('p', 'anime-stale', T('js.anime.stale_note')));
    const items = data.items || [];
    if (!items.length) {
      track.appendChild(el('p', 'muted', T('js.anime.empty')));
      return;
    }
    const fragment = document.createDocumentFragment();
    items.forEach(function (item) {
      if (item && item.id != null) fragment.appendChild(card(item));
    });
    track.appendChild(fragment);
  }

  function renderRow(id, loader) {
    loader().then(function (result) {
      paintRow(id, result, function () { renderRow(id, loader); });
    });
  }

  function renderRowSection(id, section, fallbackLoader) {
    const normalized = {
      ok: !!(section && section.ok),
      message: section && section.message ? T(section.message) : T('err.anime_unreachable'),
      data: section && section.data,
      stale: section && section.stale,
    };
    paintRow(id, normalized, function () { renderRow(id, fallbackLoader); });
  }

  function renderHero(items) {
    const hero = document.getElementById('animeSpotlight');
    hero.textContent = '';
    const item = items && items[0];
    if (!item || item.id == null) { hero.hidden = true; return; }
    const titles = item.titles || {};
    const display = titles.display || titles.romaji || titles.native || '?';
    hero.hidden = false;
    const banner = item.banner || item.cover;
    if (banner && banner.indexOf('https://') === 0) hero.style.backgroundImage = "url('" + banner.replace(/'/g, '%27') + "')";
    const inner = el('div', 'anime-hero-inner');
    inner.appendChild(el('p', 'eyebrow', T('js.anime.spotlight')));
    inner.appendChild(el('h2', 'anime-hero-title', display));
    const genres = item.genres || [];
    if (genres.length) inner.appendChild(el('p', 'anime-hero-genres', genres.join(' · ')));
    if (item.description) inner.appendChild(el('p', 'anime-hero-desc', item.description.slice(0, 220)));
    const actions = el('div', 'anime-hero-actions');
    const watch = document.createElement('a');
    watch.className = 'btn btn-primary';
    watch.href = '/anime/' + item.id + '/watch';
    watch.textContent = T('js.anime.watch_now');
    const details = document.createElement('a');
    details.className = 'btn btn-ghost';
    details.href = '/anime/' + item.id;
    details.textContent = T('js.anime.details');
    actions.appendChild(watch);
    actions.appendChild(details);
    inner.appendChild(actions);
    hero.appendChild(inner);
  }

  const HOME_PER_PAGE = 16;
  const homeRows = {
    rowTrending: function () { return getJSON('/api/anime/trending?per_page=' + HOME_PER_PAGE); },
    rowPopular: function () { return getJSON('/api/anime/popular?per_page=' + HOME_PER_PAGE); },
    rowAiring: function () { return getJSON('/api/anime/airing?per_page=' + HOME_PER_PAGE); },
  };

  function loadHomeRows() {
    Object.keys(homeRows).forEach(function (id) { renderRow(id, homeRows[id]); });
  }

  function loadHome() {
    getJSON('/api/anime/home?per_page=' + HOME_PER_PAGE).then(function (result) {
      if (!result.ok) {
        document.getElementById('animeSpotlight').hidden = true;
        showError(result.message);
        loadHomeRows();
        return;
      }
      showError('');
      const data = result.data || {};
      const spotlight = data.spotlight;
      if (spotlight && spotlight.ok) {
        renderHero((spotlight.data && spotlight.data.items) || []);
      } else {
        document.getElementById('animeSpotlight').hidden = true;
      }
      renderRowSection('rowTrending', data.trending, homeRows.rowTrending);
      renderRowSection('rowPopular', data.popular, homeRows.rowPopular);
      renderRowSection('rowAiring', data.airing, homeRows.rowAiring);
    });
  }

  /* ---------- search */
  const results = document.getElementById('animeResults');
  const grid = document.getElementById('animeResultGrid');
  const more = document.getElementById('animeMore');
  const home = document.getElementById('animeHome');

  function runSearch(append) {
    const token = ++state.token;
    if (!append) {
      grid.textContent = '';
      state.page = 1;
      grid.appendChild(el('p', 'muted', T('js.anime.loading')));
    }
    const url = '/api/anime/search?q=' + encodeURIComponent(state.query) + '&page=' + state.page + '&per_page=20';
    getJSON(url).then(function (result) {
      if (token !== state.token) return;
      if (!append) grid.textContent = '';
      if (!result.ok) {
        showError(result.message);
        more.hidden = true;
        return;
      }
      showError('');
      const data = result.data || {};
      if (data.stale && !append) grid.appendChild(el('p', 'anime-stale', T('js.anime.stale_note')));
      const items = data.items || [];
      if (!items.length && !append) grid.appendChild(el('p', 'muted', T('js.anime.empty')));
      const fragment = document.createDocumentFragment();
      items.forEach(function (item) {
        if (item && item.id != null) fragment.appendChild(card(item));
      });
      grid.appendChild(fragment);
      state.hasNext = !!data.has_next;
      more.hidden = !state.hasNext;
    });
  }

  function setSearchMode(active) {
    results.hidden = !active;
    home.hidden = active;
  }

  let timer = null;
  const input = document.getElementById('animeSearch');
  input.addEventListener('input', function () {
    clearTimeout(timer);
    timer = setTimeout(function () {
      const q = input.value.trim();
      state.query = q;
      if (!q) {
        setSearchMode(false);
        showError('');
        return;
      }
      if (q.length < 2) {
        setSearchMode(true);
        grid.textContent = '';
        grid.appendChild(el('p', 'muted', T('js.anime.search_short')));
        more.hidden = true;
        return;
      }
      setSearchMode(true);
      runSearch(false);
    }, SEARCH_DEBOUNCE);
  });
  more.addEventListener('click', function () {
    state.page += 1;
    runSearch(true);
  });

  const startQuery = new URLSearchParams(window.location.search).get('q');
  if (startQuery) {
    input.value = startQuery.slice(0, 100);
    input.dispatchEvent(new Event('input'));
  }

  loadHome();
})();
