/* Anime detail page: loads the episode list from the Miruro API in the browser (it can be slow). */
(function () {
  'use strict';

  const box = document.getElementById('animeEpisodes');
  if (!box) return;
  const BOZ = window.BOZ || {};
  const T = function (key, p) { return typeof BOZ.t === 'function' ? BOZ.t(key, p) : key; };
  const id = box.dataset.anilistId;
  const status = document.getElementById('epStatus');
  const providersEl = document.getElementById('epProviders');
  const items = document.getElementById('epItems');
  const cta = document.getElementById('epCta');

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text) node.textContent = text;
    return node;
  }

  function render(data) {
    status.hidden = true;
    const episodes = data.episodes || [];
    if (!episodes.length) {
      status.hidden = false;
      status.textContent = T('js.anime.no_sources');
      return;
    }
    const providers = data.providers || [];
    if (providers.length) {
      providersEl.hidden = false;
      providersEl.textContent = T('js.anime.providers') + ': ';
      providers.forEach(function (p) {
        const chip = el('span', 'chip', p.name + ' · ' + T('js.anime.sub') + ' ' + p.sub + (p.dub ? ' · ' + T('js.anime.dub') + ' ' + p.dub : ''));
        chip.setAttribute('dir', 'ltr');
        providersEl.appendChild(chip);
      });
    } else {
      providersEl.hidden = true;
    }

    episodes.forEach(function (ep) {
      const li = document.createElement('li');
      const link = document.createElement('a');
      link.className = 'anime-ep';
      link.href = '/anime/' + id + '/watch?ep=' + ep.number;
      if (ep.image && ep.image.indexOf('https://') === 0) {
        const img = document.createElement('img');
        img.src = ep.image;
        img.alt = '';
        img.loading = 'lazy';
        link.appendChild(img);
      } else {
        link.appendChild(el('span', 'anime-ep-noimg', String(ep.number)));
      }
      const text = el('span', 'anime-ep-text');
      const label = T('js.anime.episode', { p: ep.number }) + (ep.title ? ' · ' + ep.title : '');
      text.appendChild(el('strong', '', label));
      const meta = el('small', 'muted', [ep.air_date, ep.filler ? T('js.anime.filler') : ''].filter(Boolean).join(' · '));
      meta.setAttribute('dir', 'ltr');
      text.appendChild(meta);
      link.appendChild(text);
      link.appendChild(el('span', 'anime-ep-go', T('js.anime.watch_now')));
      li.appendChild(link);
      items.appendChild(li);
    });
    cta.hidden = false;
  }

  fetch('/api/anime/episodes/' + id, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
    .then(function (r) { return r.json().catch(function () { return { ok: false, message: T('err.anime_bad_response') }; }); })
    .catch(function () { return { ok: false, message: T('err.anime_unreachable') }; })
    .then(function (result) {
      if (!result.ok) {
        status.textContent = result.message;
        status.className = 'anime-error';
        return;
      }
      render(result.data);
    });
})();
