(function () {
  'use strict';
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  const finePointer = window.matchMedia('(hover: hover) and (pointer: fine)');
  let observer = null;
  const targets = document.querySelectorAll('.section-head, .page-head, .feature-card, .howto-card, .step, .room-card, .dash-card');

  function observeContent() {
    if (observer) observer.disconnect();
    if (reduced.matches || !('IntersectionObserver' in window)) return;
    observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        entry.target.classList.add('motion-enter');
        observer.unobserve(entry.target);
      });
    }, { threshold: 0.08 });
    targets.forEach(function (element, index) {
      if (element.classList.contains('motion-enter')) return;
      element.style.setProperty('--motion-delay', (index % 4) * 55 + 'ms');
      observer.observe(element);
    });
  }
  observeContent();
  reduced.addEventListener('change', observeContent);

  const stage = document.querySelector('.cf-hero-preview');
  if (!stage) return;
  let pending = 0, x = 0, y = 0;
  function paint() {
    pending = 0;
    stage.style.setProperty('--art-x', x * -12);
    stage.style.setProperty('--art-y', y * -9);
    stage.style.setProperty('--card-x', x * 5);
    stage.style.setProperty('--card-y', y * 4);
  }
  function queue() { if (!pending) pending = requestAnimationFrame(paint); }
  stage.addEventListener('pointermove', function (event) {
    if (reduced.matches || !finePointer.matches) return;
    const rect = stage.getBoundingClientRect();
    x = Math.max(-1, Math.min(1, (event.clientX - rect.left) / rect.width * 2 - 1));
    y = Math.max(-1, Math.min(1, (event.clientY - rect.top) / rect.height * 2 - 1));
    queue();
  });
  function reset() { x = 0; y = 0; queue(); }
  stage.addEventListener('pointerleave', reset);
  reduced.addEventListener('change', reset);
})();
