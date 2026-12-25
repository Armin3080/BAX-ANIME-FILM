/* BOZFILM dashboard niceties: animated counters and room-code formatting. */
(function () {
  'use strict';

  function animateCounter(el) {
    const target = parseInt(el.getAttribute('data-count'), 10) || 0;
    if (!target) return;
    const start = performance.now();
    const duration = 800;
    function step(now) {
      const progress = Math.min(1, (now - start) / duration);
      el.textContent = String(Math.round(target * progress));
      if (progress < 1) requestAnimationFrame(step);
    }
    el.textContent = '0';
    requestAnimationFrame(step);
  }

  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('[data-count]').forEach(animateCounter);

    document.querySelectorAll('[data-code-input]').forEach(function (input) {
      input.addEventListener('input', function () {
        input.value = input.value.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 12);
      });
    });
  });
})();
