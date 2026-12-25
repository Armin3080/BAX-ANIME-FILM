/* BOZFILM step-by-step room creation: source -> episodes -> details -> review. */
(function () {
  'use strict';

  const BOZ = (window.BOZ = window.BOZ || {});
  const root = document.querySelector('.wizard');
  if (!root || !BOZ.episodes) return;

  const LAST_STEP = 4;
  const state = { step: 1, kind: 'anime', source: null, season: null };
  const panes = root.querySelectorAll('.wiz-pane');
  const steps = root.querySelectorAll('#wizSteps li');
  const errorEl = document.getElementById('wizError');
  const nextBtn = document.getElementById('wizNext');
  const backBtn = document.getElementById('wizBack');
  const episodes = BOZ.episodes.mount(document.getElementById('episodeManager'), { playable: false });

  function showError(message) {
    errorEl.textContent = message || '';
    errorEl.hidden = !message;
  }

  function setStep(step) {
    state.step = step;
    panes.forEach(function (pane) {
      pane.hidden = Number(pane.getAttribute('data-pane')) !== step;
    });
    steps.forEach(function (item) {
      const n = Number(item.getAttribute('data-step'));
      item.classList.toggle('is-active', n === step);
      item.classList.toggle('is-done', n < step);
    });
    backBtn.hidden = step === 1;
    nextBtn.querySelector('span').textContent = step === LAST_STEP ? BOZ.t('js.wizard.create') : BOZ.t('js.wizard.next');
    nextBtn.classList.toggle('is-create', step === LAST_STEP);
    showError('');
    if (step === 2) prepareEpisodes();
    if (step === 4) renderReview();
  }

  function prepareEpisodes() {
    const hint = document.getElementById('wizHint');
    hint.textContent = state.kind === 'movie' ? BOZ.t('js.wizard.hint_movie') : BOZ.t('js.wizard.hint_series');
    if (state.kind === 'movie' && episodes.count() === 0) {
      episodes.setSeasons([{ episodes: [{ title: state.source ? state.source.title : '' }] }]);
    }
    episodes.ensure();
  }

  function renderReview() {
    const review = document.getElementById('wizReview');
    const name = document.getElementById('wizName').value.trim();
    const isPrivate = document.getElementById('wizPrivate').checked;
    const seasons = episodes.payload();
    const linked = seasons.reduce(function (n, s) {
      return n + s.episodes.filter(function (e) { return e.video_url; }).length;
    }, 0);
    const poster = state.source && state.source.poster;
    review.textContent = '';
    if (poster) {
      const img = document.createElement('img');
      img.src = poster;
      img.alt = '';
      img.className = 'wiz-poster';
      review.appendChild(img);
    }
    const rows = [
      [BOZ.t('js.wizard.name'), name],
      [BOZ.t('js.wizard.sum_seasons'), String(seasons.length)],
      [BOZ.t('js.wizard.sum_episodes'), String(episodes.count())],
      [BOZ.t('js.wizard.sum_links'), String(linked)],
      [BOZ.t('js.wizard.sum_visibility'), isPrivate ? BOZ.t('js.wizard.private_short') : BOZ.t('js.wizard.public')],
    ];
    const dl = document.createElement('dl');
    rows.forEach(function (row) {
      const dt = document.createElement('dt');
      dt.textContent = row[0];
      const dd = document.createElement('dd');
      dd.textContent = row[1];
      dl.appendChild(dt);
      dl.appendChild(dd);
    });
    review.appendChild(dl);
  }

  function validate(step) {
    if (step === 1 && state.kind === 'anime' && !state.source) {
      return BOZ.t('js.wizard.anime_pick_hint');
    }
    if (step === 2 && episodes.count() === 0) return BOZ.t('js.wizard.need_episode');
    if (step === 3 && !document.getElementById('wizName').value.trim()) return BOZ.t('js.wizard.need_name');
    return null;
  }

  function create() {
    nextBtn.disabled = true;
    nextBtn.querySelector('span').textContent = BOZ.t('js.wizard.creating');
    const body = {
      name: document.getElementById('wizName').value.trim(),
      description: document.getElementById('wizDescription').value.trim(),
      is_private: document.getElementById('wizPrivate').checked,
      password: document.getElementById('wizPassword').value,
      seasons: episodes.payload(),
    };
    BOZ.postJSON('/rooms/wizard', body).then(function (result) {
      if (result.ok && result.redirect) {
        BOZ.toast(result.message || '', 'success');
        window.location.href = result.redirect;
        return;
      }
      showError(result.message || BOZ.t('js.common.network_error'));
      nextBtn.disabled = false;
      nextBtn.querySelector('span').textContent = BOZ.t('js.wizard.create');
    });
  }

  nextBtn.addEventListener('click', function () {
    const problem = validate(state.step);
    if (problem) {
      showError(problem);
      return;
    }
    if (state.step === LAST_STEP) {
      create();
      return;
    }
    if (state.step === 1) {
      const name = state.source && state.source.title;
      const nameInput = document.getElementById('wizName');
      if (name && !nameInput.value) nameInput.value = name;
    }
    setStep(state.step + 1);
  });

  backBtn.addEventListener('click', function () {
    if (state.step > 1) setStep(state.step - 1);
  });

  document.querySelectorAll('input[name="kind"]').forEach(function (radio) {
    radio.addEventListener('change', function () {
      state.kind = radio.value;
      state.source = null;
      state.season = null;
      clearSearch();
    });
  });

    function clearSearch() {
    const results = document.getElementById('wizResults');
    const show = document.getElementById('wizShow');
    const selected = document.getElementById('wizSelected');
    if (results) results.textContent = '';
    if (show) { show.textContent = ''; show.hidden = true; }
    if (selected) { selected.textContent = ''; selected.hidden = true; }
  }

  function getJSON(url) {
    return fetch(url, { credentials: 'same-origin', headers: { 'Accept': 'application/json', 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.json(); })
      .catch(function () { return { ok: false, message: BOZ.t('js.common.network_error') }; });
  }


  document.getElementById('wizManual').addEventListener('click', function () {
    state.source = null;
    clearSearch();
    setStep(2);
  });

  /* ---------- anime catalogue / search inside wizard ---------- */
  function renderAnimeResults(items) {
    const box = document.getElementById('wizResults');
    if (!box) return;
    box.textContent = '';
    if (!items || !items.length) {
      box.appendChild(Object.assign(document.createElement('p'), {
        className: 'muted small',
        textContent: BOZ.t('js.wizard.anime_empty'),
      }));
      return;
    }
    items.forEach(function (item) {
      const id = item.id;
      const title = (item.titles && item.titles.display) || item.title || ('#' + id);
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'wiz-result';
      btn.setAttribute('role', 'option');
      if (item.cover) {
        const img = document.createElement('img');
        img.src = item.cover;
        img.alt = '';
        img.loading = 'lazy';
        btn.appendChild(img);
      } else {
        const fb = document.createElement('span');
        fb.className = 'wiz-result-fallback';
        fb.textContent = String(title).slice(0, 1);
        btn.appendChild(fb);
      }
      const strong = document.createElement('strong');
      strong.textContent = title;
      btn.appendChild(strong);
      const meta = [item.year, item.format, item.episodes].filter(Boolean).join(' · ');
      if (meta) {
        const small = document.createElement('small');
        small.textContent = meta;
        small.dir = 'ltr';
        btn.appendChild(small);
      }
      btn.addEventListener('click', function () {
        showError('');
        const hint = document.getElementById('wizSearchHint');
        if (hint) hint.textContent = BOZ.t('js.wizard.anime_loading');
        loadAnime(id);
      });
      box.appendChild(btn);
    });
  }

  function loadAnimeCatalogue(query) {
    const hint = document.getElementById('wizSearchHint');
    const box = document.getElementById('wizResults');
    if (hint) hint.textContent = BOZ.t('js.wizard.anime_loading');
    if (box) box.textContent = '';
    const url = query
      ? '/api/anime/search?q=' + encodeURIComponent(query) + '&per_page=24'
      : '/api/anime/trending?per_page=24';
    getJSON(url).then(function (result) {
      if (!result.ok) {
        showError(result.message || BOZ.t('js.common.network_error'));
        if (hint) hint.textContent = '';
        return;
      }
      const items = (result.data && (result.data.items || result.data.results)) || result.items || [];
      renderAnimeResults(items);
      if (hint) {
        hint.textContent = query
          ? BOZ.t('js.wizard.anime_pick_hint')
          : BOZ.t('js.wizard.anime_pick_hint');
      }
    });
  }

  function syncSourceUi() {
    const searchBox = document.getElementById('wizSearchBox');
    if (!searchBox) return;
    const isAnime = state.kind === 'anime';
    searchBox.hidden = !isAnime;
    if (isAnime) loadAnimeCatalogue('');
  }

  const searchInput = document.getElementById('wizSearch');
  const searchBtn = document.getElementById('wizSearchBtn');
  if (searchBtn) {
    searchBtn.addEventListener('click', function () {
      loadAnimeCatalogue((searchInput && searchInput.value || '').trim());
    });
  }
  if (searchInput) {
    searchInput.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter') {
        ev.preventDefault();
        loadAnimeCatalogue(searchInput.value.trim());
      }
    });
  }

  // refresh catalogue when kind changes
  document.querySelectorAll('input[name="kind"]').forEach(function (radio) {
    radio.addEventListener('change', function () {
      syncSourceUi();
    });
  });
  syncSourceUi();


  /* ---------- opened from an anime page: load season episodes for a watch room */
  function loadAnime(id) {
    showError('');
    Promise.all([getJSON('/api/anime/info/' + id), getJSON('/api/anime/episodes/' + id)]).then(function (results) {
      const info = results[0];
      const eps = results[1];
      if (!info.ok || !eps.ok) {
        setStep(1);
        showError((!info.ok && info.message) || eps.message);
        return;
      }
      const list = [];
      (eps.data.episodes || []).forEach(function (ep) {
        const number = Number(ep.number) || (list.length + 1);
        const ref = ep.anime_watch_id || ('ani:' + id + ':' + number);
        list.push({
          number: number,
          title: ep.title || '',
          runtime: ep.duration ? Math.round(Number(ep.duration) / 60) : 0,
          video_url: '',
          subtitle_url: '',
          anime_watch_id: ref,
        });
      });
      // Fallback: AniList episode count when provider metadata is empty.
      if (!list.length) {
        const total = Number(info.data.episodes) || 0;
        for (let n = 1; n <= Math.min(total, 500); n++) {
          list.push({
            number: n,
            title: '',
            runtime: 0,
            video_url: '',
            subtitle_url: '',
            anime_watch_id: 'ani:' + id + ':' + n,
          });
        }
      }
      if (!list.length) {
        setStep(1);
        showError(BOZ.t('js.anime.no_sources'));
        return;
      }
      state.kind = 'series';
      state.source = {
        title: (info.data.titles && info.data.titles.display) || ('Anime ' + id),
        poster: info.data.cover || '',
      };
      episodes.setSeasons([{ episodes: list }]);
      document.getElementById('wizName').value = state.source.title;
      setStep(2);
      document.getElementById('wizHint').textContent = BOZ.t('js.anime.loaded_from_aniflow');
    });
  }

  const animeId = Number(root.getAttribute('data-anime-id')) || 0;
  if (animeId) loadAnime(animeId);
  else setStep(1);
})();
