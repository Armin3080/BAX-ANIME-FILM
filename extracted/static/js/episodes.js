/* BOZFILM episode manager: seasons, episodes and their links.
 * Shared by the room settings dialog and the step-by-step room wizard. */
(function () {
  'use strict';

  const BOZ = (window.BOZ = window.BOZ || {});
  const MAX_SEASONS = 30;
  const MAX_EPISODES = 1000;

  function h(tag, attrs, children) {
    const el = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (key) {
      const value = attrs[key];
      if (value === false || value === null || value === undefined) return;
      if (key === 'text') el.textContent = value;
      else if (key.indexOf('on') === 0) el.addEventListener(key.slice(2), value);
      else el.setAttribute(key, value === true ? '' : String(value));
    });
    (children || []).forEach(function (child) { if (child) el.appendChild(child); });
    return el;
  }

  function icon(name) {
    const holder = document.createElement('span');
    holder.innerHTML = '<svg class="ic" aria-hidden="true"><use href="#i-' + name + '"></use></svg>';
    return holder.firstChild;
  }

  function pad(n) { return String(n).padStart(2, '0'); }
  function uid() { return 'u' + Math.random().toString(36).slice(2, 9); }

  function makeEpisode(source, number) {
    source = source || {};
    return {
      uid: uid(),
      id: source.id || null,
      number: number,
      title: source.title || '',
      runtime: source.runtime || '',
      video_url: source.video_url || '',
      dub_url: source.dub_url || '',
      subtitle_url: source.subtitle_url || '',
      anime_watch_id: source.anime_watch_id || null,
      open: false,
      showSub: !!source.subtitle_url,
    };
  }

  function makeSeason(number, episodes) {
    return { uid: uid(), number: number, open: true, episodes: episodes || [] };
  }

  function postJSON(url, body) {
    const meta = document.querySelector('meta[name="csrf-token"]');
    const token = (meta && meta.content) || (window.BOZ_CONFIG && window.BOZ_CONFIG.csrf) || '';
    return fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'X-CSRFToken': token,
        'X-Requested-With': 'fetch',
      },
      body: JSON.stringify(body || {}),
    })
      .then(function (response) {
        return response.json().catch(function () { return { ok: false, message: BOZ.t('js.common.network_error') }; });
      })
      .catch(function () { return { ok: false, message: BOZ.t('js.common.network_error') }; });
  }
  BOZ.postJSON = postJSON;

  function linkInput(target, key, placeholder, onChange, inputType) {
    const input = h('input', {
      class: 'input ep-link',
      type: inputType || 'url',
      dir: 'ltr',
      maxlength: 500,
      placeholder: placeholder,
      value: target[key] || '',
      'aria-label': placeholder,
    });
    input.addEventListener('input', function () {
      target[key] = input.value.trim();
      if (onChange) onChange(target[key]);
    });
    return input;
  }

  function mount(container, options) {
    if (!container) return null;
    const opts = Object.assign({ playable: false, base: '' }, options || {});
    let seasons = [];
    const list = h('div', { class: 'ep-list' });
    container.classList.add('ep-manager');
    container.appendChild(list);

    function total() {
      return seasons.reduce(function (sum, season) { return sum + season.episodes.length; }, 0);
    }

    function renumber() {
      seasons.forEach(function (season, si) {
        season.number = si + 1;
        season.episodes.forEach(function (episode, ei) { episode.number = ei + 1; });
      });
    }

    function play(episode, version) {
      if (!episode.id) {
        BOZ.toast(BOZ.t('js.ep.save_first'), 'warning');
        return;
      }
      postJSON(opts.base + '/episodes/' + episode.id + '/play', {
        version: version
      }).then(function (result) {
        BOZ.toast(result.message || '', result.ok ? 'success' : 'error');
      });
    }

    function renderEpisode(season, episode, index) {
      const label = 'S' + pad(season.number) + 'E' + pad(episode.number);
      const titleInput = h('input', {
        class: 'input ep-title',
        value: episode.title,
        maxlength: 200,
        placeholder: BOZ.t('js.ep.episode_title'),
        'aria-label': BOZ.t('js.ep.episode_title'),
      });
      titleInput.addEventListener('input', function () { episode.title = titleInput.value; });

      const minutes = h('input', {
        class: 'input ep-min',
        type: 'number',
        min: 0,
        max: 1000,
        value: episode.runtime,
        placeholder: BOZ.t('js.ep.minutes'),
        'aria-label': BOZ.t('js.ep.minutes'),
      });
      minutes.addEventListener('input', function () { episode.runtime = minutes.value; });

      const noDub = h('span', { class: 'ep-nodub', text: BOZ.t('js.ep.no_dub'), hidden: !!episode.dub_url });
      const dubInput = linkInput(episode, 'dub_url', BOZ.t('js.ep.dub'), function (value) {
        noDub.hidden = !!value;
      });

      const subButton = h('button', {
        type: 'button',
        class: 'ep-chip-btn' + (episode.showSub ? ' is-on' : ''),
        onclick: function () { episode.showSub = !episode.showSub; render(); },
      }, [icon('cc'), h('span', { text: BOZ.t('js.ep.add_sub') })]);

      const editButton = h('button', {
        type: 'button',
        class: 'icon-btn' + (episode.open ? ' is-on' : ''),
        title: BOZ.t('js.ep.edit'),
        'aria-label': BOZ.t('js.ep.edit'),
        onclick: function () { episode.open = !episode.open; render(); },
      }, [icon('edit')]);

      const removeButton = h('button', {
        type: 'button',
        class: 'icon-btn ep-remove',
        title: BOZ.t('js.ep.delete_episode'),
        'aria-label': BOZ.t('js.ep.delete_episode'),
        onclick: function () {
          season.episodes.splice(index, 1);
          renumber();
          render();
        },
      }, [icon('close')]);

      const autoBadge = episode.anime_watch_id
        ? h('span', { class: 'ep-auto', text: (function(){ var s=BOZ.t('js.anime.auto_source'); return (s && s.indexOf('Miruro')===-1)?s:'منبع خودکار AniFlow'; })() })
        : null;

      // Compact top bar: drag · title · badges · code · actions
      const top = h('div', { class: 'ep-row-top' }, [
        h('span', { class: 'ep-drag', 'aria-hidden': 'true' }, [icon('drag')]),
        titleInput,
        h('div', { class: 'ep-badges' }, [
          autoBadge,
          h('span', { class: 'ep-code', text: label }),
        ].filter(Boolean)),
        h('div', { class: 'ep-actions' }, [
          editButton,
          subButton,
          removeButton,
        ]),
      ]);

      // Optional rows only when needed / open
      const rows = [top];
      if (episode.showSub || episode.subtitle_url) {
        const subLink = linkInput(episode, 'subtitle_url', BOZ.t('js.ep.subtitle'), null, 'text');
        const fileInput = h('input', {
          type: 'file',
          accept: '.vtt,.srt,.ass,.ssa,.sbv,.sub,text/vtt',
          class: 'ep-sub-file',
          hidden: true,
        });
        const uploadBtn = h('button', {
          type: 'button',
          class: 'btn btn-ghost btn-sm ep-sub-upload',
          onclick: function () { fileInput.click(); },
        }, [h('span', { text: BOZ.t('js.ep.upload_sub') || 'آپلود زیرنویس' })]);
        const status = h('span', { class: 'muted small ep-sub-status', text: episode.subtitle_url ? (BOZ.t('js.ep.sub_ready') || 'زیرنویس آماده') : '' });
        fileInput.addEventListener('change', function () {
          const file = fileInput.files && fileInput.files[0];
          if (!file) return;
          status.textContent = BOZ.t('js.ep.uploading') || 'در حال آپلود…';
          const token = (typeof BOZ.csrf === 'function' ? BOZ.csrf() : '') ||
            ((document.querySelector('meta[name="csrf-token"]') || {}).content || '');
          const fd = new FormData();
          fd.append('subtitle', file);
          fd.append('csrf_token', token);
          if (episode.id) fd.append('episode_id', String(episode.id));
          const url = opts.base
            ? (opts.base + '/episodes/subtitle')
            : '/rooms/subtitle-upload';
          fetch(url, {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Accept': 'application/json',
              'X-Requested-With': 'fetch',
              'X-CSRFToken': token,
            },
            body: fd,
          }).then(function (r) {
            return r.json().catch(function () {
              return { ok: false, message: BOZ.t('js.common.network_error') || 'خطا' };
            }).then(function (result) {
              result = result || {};
              result._status = r.status;
              return result;
            });
          }).then(function (result) {
            if (result && result.ok && result.url) {
              // Prefer same-origin path so server-side validation accepts /media/subtitles/...
              var href = result.url;
              try {
                if (href.indexOf('http') === 0) {
                  var u = new URL(href, window.location.origin);
                  if (u.origin === window.location.origin && u.pathname.indexOf('/media/subtitles/') === 0) {
                    href = u.pathname;
                  }
                }
              } catch (e) {}
              episode.subtitle_url = href;
              episode.showSub = true;
              subLink.value = href;
              subLink.setCustomValidity('');
              status.textContent = BOZ.t('js.ep.sub_ready') || 'زیرنویس آماده';
              BOZ.toast(result.message || '', 'success');
              if (result.is_active && window.BOZ && BOZ.player && BOZ.player.setSubtitle) {
                BOZ.player.setSubtitle(href);
              }
              // Persist immediately when editing an existing room episode list
              if (opts.base && typeof opts.onSubtitleUploaded === 'function') {
                opts.onSubtitleUploaded(episode);
              }
            } else {
              status.textContent = '';
              BOZ.toast((result && result.message) || (BOZ.t('js.common.network_error') || 'خطا'), 'error');
            }
          }).catch(function () {
            status.textContent = '';
            BOZ.toast(BOZ.t('js.common.network_error') || 'خطا', 'error');
          }).then(function () { fileInput.value = ''; });
        });
        rows.push(h('div', { class: 'ep-row-field ep-sub-box' }, [
          subLink,
          h('div', { class: 'ep-sub-actions' }, [uploadBtn, fileInput, status]),
        ]));
      }
      if (episode.open) {
        rows.push(h('div', { class: 'ep-row-dub' }, [dubInput, noDub]));
        const playButtons = [];
        if (opts.playable) {
          playButtons.push(h('button', {
            type: 'button',
            class: 'btn btn-ghost btn-sm',
            onclick: function () { play(episode, 'main'); },
          }, [icon('play'), h('span', { text: BOZ.t('js.ep.play') })]));
          if (episode.dub_url || episode.anime_watch_id) {
            playButtons.push(h('button', {
              type: 'button',
              class: 'btn btn-ghost btn-sm',
              onclick: function () { play(episode, 'dub'); },
            }, [icon('headphones'), h('span', { text: BOZ.t('js.ep.play_dub') })]));
          }
        }
        rows.push(h('div', { class: 'ep-detail' }, [
          h('label', { class: 'field' }, [
            h('span', { class: 'field-label', text: BOZ.t('js.ep.video') }),
            linkInput(episode, 'video_url', BOZ.t('js.ep.video')),
          ]),
          h('label', { class: 'field' }, [
            h('span', { class: 'field-label', text: BOZ.t('js.ep.subtitle') }),
            linkInput(episode, 'subtitle_url', BOZ.t('js.ep.subtitle'), null, 'text'),
          ]),
          h('label', { class: 'field' }, [
            h('span', { class: 'field-label', text: BOZ.t('js.ep.minutes') }),
            minutes,
          ]),
          h('div', { class: 'ep-detail-actions' }, playButtons),
        ]));
      }

      return h('div', { class: 'ep-row' + (episode.open ? ' is-open' : '') + (episode.anime_watch_id ? ' is-auto' : '') }, rows);
    }

    function renderSeason(season, index) {
      const toggle = h('button', {
        type: 'button',
        class: 'ep-toggle',
        'aria-expanded': season.open ? 'true' : 'false',
        onclick: function () { season.open = !season.open; render(); },
      }, [
        icon('chevron'),
        h('span', { class: 'ep-season-name', text: BOZ.t('js.ep.season', { p: season.number }) }),
        h('span', { class: 'chip', text: BOZ.t('js.ep.count', { p: season.episodes.length }) }),
      ]);
      const removeSeason = h('button', {
        type: 'button',
        class: 'icon-btn ep-remove',
        title: BOZ.t('js.ep.delete_season'),
        'aria-label': BOZ.t('js.ep.delete_season'),
        onclick: function () {
          if (!window.confirm(BOZ.t('js.ep.confirm_delete'))) return;
          seasons.splice(index, 1);
          renumber();
          render();
        },
      }, [icon('trash')]);
      const body = h('div', { class: 'ep-season-body', hidden: !season.open });
      season.episodes.forEach(function (episode, ei) { body.appendChild(renderEpisode(season, episode, ei)); });
      body.appendChild(h('button', {
        type: 'button',
        class: 'btn btn-ghost btn-sm ep-add-episode',
        onclick: function () {
          if (total() >= MAX_EPISODES) return;
          season.episodes.push(makeEpisode(null, season.episodes.length + 1));
          renumber();
          render();
        },
      }, [icon('plus'), h('span', { text: BOZ.t('js.ep.add_episode') })]));
      return h('div', { class: 'ep-season' + (season.open ? ' is-open' : '') }, [
        h('div', { class: 'ep-season-head' }, [toggle, removeSeason]),
        body,
      ]);
    }

    function render() {
      list.textContent = '';
      if (!seasons.length) list.appendChild(h('p', { class: 'ep-empty', text: BOZ.t('js.ep.empty') }));
      seasons.forEach(function (season, index) { list.appendChild(renderSeason(season, index)); });
      list.appendChild(h('button', {
        type: 'button',
        class: 'btn btn-primary btn-sm ep-add-season',
        onclick: function () {
          if (seasons.length >= MAX_SEASONS) return;
          seasons.push(makeSeason(seasons.length + 1, [makeEpisode(null, 1)]));
          renumber();
          render();
        },
      }, [icon('plus'), h('span', { text: BOZ.t('js.ep.add_season') })]));
      list.appendChild(h('p', { class: 'ep-hint', text: BOZ.t('js.ep.hint') }));
    }

    function fromPayload(payloadSeasons) {
      return (payloadSeasons || []).map(function (season, si) {
        return makeSeason(si + 1, (season.episodes || []).map(function (ep, ei) {
          return makeEpisode(ep, ei + 1);
        }));
      });
    }

    function seasonsPayload() {
      return seasons.map(function (season) {
        return {
          number: season.number,
          episodes: season.episodes.map(function (ep) {
            return {
              number: ep.number,
              title: ep.title,
              runtime: Number(ep.runtime) || 0,
              video_url: ep.video_url,
              dub_url: ep.dub_url,
              subtitle_url: ep.subtitle_url,
              anime_watch_id: ep.anime_watch_id || null,
            };
          }),
        };
      });
    }

    const api = {
      payload: seasonsPayload,
      count: total,
      seasonCount: function () { return seasons.length; },
      setSeasons: function (list) {
        seasons = fromPayload(list);
        renumber();
        render();
      },
      importSeason: function (episodes) {
        if (seasons.length >= MAX_SEASONS) return false;
        const converted = (episodes || []).map(function (ep, ei) {
          return makeEpisode({ title: ep.title, runtime: ep.runtime }, ei + 1);
        });
        seasons.push(makeSeason(seasons.length + 1, converted));
        renumber();
        render();
        return true;
      },
      syncIds: function (payloadSeasons) {
        (payloadSeasons || []).forEach(function (srcSeason) {
          const targetSeason = seasons.find(function (s) { return s.number === srcSeason.number; });
          if (!targetSeason) return;
          (srcSeason.episodes || []).forEach(function (srcEp) {
            const targetEp = targetSeason.episodes.find(function (e) { return e.number === srcEp.number; });
            if (targetEp && srcEp.id) targetEp.id = srcEp.id;
          });
        });
      },
      ensure: function () {
        if (!seasons.length) seasons.push(makeSeason(1, [makeEpisode(null, 1)]));
        render();
      },
    };
    render();
    return api;
  }

  BOZ.episodes = { mount: mount };

  /* ------------------------------------------------ room settings dialog */
  function initRoomSettings() {
    const cfg = window.BOZ_ROOM;
    const container = document.getElementById('episodeManager');
    if (cfg && container) {
      const api = mount(container, {
        playable: true,
        base: cfg.base,
        onSubtitleUploaded: function () {
          // Best-effort persist; upload itself already stored the file.
          postJSON(cfg.base + '/episodes', { seasons: api.payload() }).then(function (result) {
            if (result && result.ok) {
              if (result.seasons) {
                cfg.episodes = result.seasons;
                api.syncIds(result.seasons);
              }
              if (result.active_subtitle && window.BOZ && BOZ.player && BOZ.player.setSubtitle) {
                BOZ.player.setSubtitle(result.active_subtitle);
              }
            } else if (result && result.message) {
              BOZ.toast(result.message, 'error');
            }
          });
        },
      });
      api.setSeasons(cfg.episodes || []);
      const save = document.getElementById('saveEpisodes');
      if (save) {
        save.addEventListener('click', function () {
          save.disabled = true;
          postJSON(cfg.base + '/episodes', { seasons: api.payload() }).then(function (result) {
            if (result && result.ok && result.seasons) {
              cfg.episodes = result.seasons;
              api.syncIds(result.seasons);
            }
            if (result && result.ok && typeof result.active_subtitle === 'string' && window.BOZ && BOZ.player && BOZ.player.setSubtitle) {
              BOZ.player.setSubtitle(result.active_subtitle);
            }
            BOZ.toast(result.message || '', result.ok ? 'success' : 'error');
          }).then(function () { save.disabled = false; });
        });
      }
    }

    const tabs = document.querySelectorAll('[data-ms-tab]');
    tabs.forEach(function (tab) {
      tab.addEventListener('click', function () {
        const name = tab.getAttribute('data-ms-tab');
        tabs.forEach(function (other) { other.classList.toggle('is-active', other === tab); });
        document.querySelectorAll('[data-ms-panel]').forEach(function (panel) {
          panel.classList.toggle('is-active', panel.getAttribute('data-ms-panel') === name);
        });
      });
    });
  }


  /* Next / previous episode for controllers */
  function initEpisodeNav() {
    const cfg = window.BOZ_ROOM;
    if (!cfg || !cfg.base) return;
    const prevBtn = document.getElementById('btnPrevEp');
    const nextBtn = document.getElementById('btnNextEp');
    if (!prevBtn && !nextBtn) return;

    function flatEpisodes() {
      const seasons = cfg.episodes || [];
      const list = [];
      seasons.forEach(function (season) {
        (season.episodes || []).forEach(function (ep) {
          if (ep && ep.id) list.push(ep);
        });
      });
      return list;
    }

    function currentIndex(list) {
      const title = (cfg.videoTitle || '').toString();
      // Prefer matching by id if host set currentEpisodeId
      if (cfg.currentEpisodeId) {
        const byId = list.findIndex(function (e) { return String(e.id) === String(cfg.currentEpisodeId); });
        if (byId >= 0) return byId;
      }
      // Fallback: match SxxExx in video title
      for (let i = 0; i < list.length; i++) {
        const code = 'S' + String(list[i].season_number || 1).padStart(2, '0') + 'E' + String(list[i].number || list[i].episode_number || 0).padStart(2, '0');
        if (title.indexOf(code) >= 0) return i;
      }
      return -1;
    }

    function playAt(delta) {
      const list = flatEpisodes();
      if (!list.length) {
        BOZ.toast(BOZ.t('js.room.next_fail'), 'error');
        return;
      }
      let idx = currentIndex(list);
      if (idx < 0) idx = 0;
      else idx = idx + delta;
      if (idx < 0 || idx >= list.length) {
        BOZ.toast(BOZ.t('js.room.next_fail'), 'error');
        return;
      }
      const ep = list[idx];
      postJSON(cfg.base + '/episodes/' + ep.id + '/play', {
        version: 'main'
      }).then(function (result) {
        if (result.ok) {
          cfg.currentEpisodeId = ep.id;
          BOZ.toast(BOZ.t('js.room.next_ok'), 'success');
          // State will sync over socket; soft-reload source via room state if available
          if (result.data && result.data.video_url && window.BOZ && BOZ.player) {
            BOZ.player.setSource(result.data.video_url, result.data.subtitle_src || '');
          }
        } else {
          BOZ.toast(result.message || BOZ.t('js.room.next_fail'), 'error');
        }
      });
    }

    if (prevBtn) prevBtn.addEventListener('click', function () { playAt(-1); });
    if (nextBtn) nextBtn.addEventListener('click', function () { playAt(1); });
  }
  initRoomSettings();
  initEpisodeNav();

})();
