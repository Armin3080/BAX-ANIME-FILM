/* BOZFILM horizontal rails: full-bleed scroll rows with arrow controls, drag to scroll,
   a scroll-progress line and staggered card reveals. Works on rows that are filled later. */
(function () {
  'use strict';

  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const revealer = 'IntersectionObserver' in window
    ? new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          entry.target.classList.add('is-in');
          revealer.unobserve(entry.target);
        });
      }, { rootMargin: '0px 12% 0px 12%', threshold: 0.12 })
    : null;

  function arrow(label, direction) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'rail-btn';
    b.dataset.dir = String(direction);
    b.setAttribute('aria-label', label);
    b.innerHTML = direction < 0
      ? '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 5l-7 7 7 7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>'
      : '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5l7 7-7 7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
    return b;
  }

  function step(track, direction) {
    const card = track.querySelector('.anime-card');
    const gap = parseFloat(getComputedStyle(track).columnGap) || 0;
    const width = card ? card.getBoundingClientRect().width + gap : 220;
    track.scrollBy({ left: direction * width * 2, behavior: reduceMotion ? 'auto' : 'smooth' });
  }

  function enhance(track) {
    if (track.dataset.rail) return;
    track.dataset.rail = '1';
    track.tabIndex = 0;
    const row = track.closest('.anime-row');
    if (!row) return;

    const head = row.querySelector('.section-head');
    const controls = document.createElement('div');
    controls.className = 'rail-controls';
    const prev = arrow('←', -1);
    const next = arrow('→', 1);
    controls.append(prev, next);
    if (head) head.appendChild(controls);

    const progress = document.createElement('div');
    progress.className = 'rail-progress';
    progress.setAttribute('aria-hidden', 'true');
    progress.appendChild(document.createElement('i'));
    track.insertAdjacentElement('afterend', progress);

    prev.addEventListener('click', function () { step(track, -1); });
    next.addEventListener('click', function () { step(track, 1); });

    track.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowRight') { e.preventDefault(); step(track, 1); }
      if (e.key === 'ArrowLeft') { e.preventDefault(); step(track, -1); }
    });

    /* drag to scroll with the mouse; a drag never turns into a click */
    let dragging = false, moved = false, startX = 0, startScroll = 0;
    track.addEventListener('pointerdown', function (e) {
      if (e.pointerType !== 'mouse' || e.button !== 0) return;
      dragging = true; moved = false;
      startX = e.clientX; startScroll = track.scrollLeft;
    });
    window.addEventListener('pointermove', function (e) {
      if (!dragging) return;
      const dx = e.clientX - startX;
      if (Math.abs(dx) > 4) moved = true;
      if (moved) track.scrollLeft = startScroll - dx;
    });
    window.addEventListener('pointerup', function () {
      if (!dragging) return;
      dragging = false;
      if (moved) track.classList.add('is-dragging-end');
      setTimeout(function () { track.classList.remove('is-dragging-end'); }, 0);
    });
    track.addEventListener('click', function (e) {
      if (track.classList.contains('is-dragging-end')) { e.preventDefault(); e.stopPropagation(); }
    }, true);

    /* progress line follows the scroll position */
    let frame = 0;
    function paint() {
      frame = 0;
      const max = track.scrollWidth - track.clientWidth;
      const ratio = max > 0 ? Math.min(1, Math.abs(track.scrollLeft) / max) : 1;
      const visible = track.clientWidth / Math.max(1, track.scrollWidth);
      progress.firstChild.style.width = Math.max(12, visible * 100).toFixed(1) + '%';
      progress.firstChild.style.insetInlineStart = (ratio * (100 - Math.max(12, visible * 100))).toFixed(1) + '%';
    }
    track.addEventListener('scroll', function () {
      if (!frame) frame = requestAnimationFrame(paint);
    }, { passive: true });
    paint();

    track.querySelectorAll('.anime-card').forEach(reveal);
  }

  function reveal(card, index) {
    if (card.dataset.revealed) return;
    card.dataset.revealed = '1';
    card.style.setProperty('--i', String(index || 0));
    if (revealer && !reduceMotion) revealer.observe(card);
    else card.classList.add('is-in');
  }

  function scan(root) {
    root.querySelectorAll('.anime-track').forEach(enhance);
    const cards = [];
    if (root.matches && root.matches('.anime-card')) cards.push(root);
    root.querySelectorAll('.anime-card').forEach(function (card) { cards.push(card); });
    cards.forEach(function (card) {
      if (card.dataset.revealed) return;
      const track = card.closest('.anime-track');
      const siblings = track ? Array.prototype.slice.call(track.querySelectorAll('.anime-card')) : [card];
      reveal(card, siblings.indexOf(card));
    });
  }

  scan(document);
  new MutationObserver(function (mutations) {
    mutations.forEach(function (m) {
      m.addedNodes.forEach(function (node) {
        if (node.nodeType === 1) scan(node);
      });
    });
  }).observe(document.body, { childList: true, subtree: true });
})();
