// Scroll-driven story: progress through a pinned scene reveals each [data-at] threshold.
// Without JavaScript, or with reduced motion, the section stays a static, fully built diagram.
(() => {
  const story = document.querySelector('.story');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const canvas = story.querySelector('.story-canvas');
  const items = [...story.querySelectorAll('[data-at]')].map(element => [element, Number(element.dataset.at)]);
  const steps = [...story.querySelectorAll('.story-steps li')];
  let frame = 0, visible = false;
  function align() {
    alignJoin(canvas, '.story-customers > div:nth-child(2)', '.story-fk', '.story-link');
  }
  function update() {
    frame = 0;
    const animate = !reduced.matches;
    story.toggleAttribute('data-animate', animate);
    const box = story.getBoundingClientRect();
    // Start while the section scrolls in, finish as its pinned range ends.
    const start = innerHeight * .35, distance = box.height - innerHeight + start;
    const progress = animate ? Math.min(1, Math.max(0, (start - box.top) / distance)) : 1;
    story.style.setProperty('--progress', progress.toFixed(4));
    for (const [element, at] of items) element.classList.toggle('on', progress >= at);
    const active = steps.findLastIndex(step => progress >= Number(step.dataset.at));
    steps.forEach((step, index) => index === active ? step.setAttribute('aria-current', 'step') : step.removeAttribute('aria-current'));
  }
  function schedule() { if (!frame) frame = requestAnimationFrame(update); }
  addEventListener('scroll', () => { if (visible) schedule(); }, { passive: true });
  addEventListener('resize', () => { schedule(); align(); });
  reduced.addEventListener('change', () => { update(); align(); });
  // Tables slide in; measure the join once they settle.
  canvas.addEventListener('transitionend', event => { if (event.target.classList.contains('story-table')) align(); });
  if ('IntersectionObserver' in window) new IntersectionObserver(entries => {
    visible = entries[0].isIntersecting;
    schedule();
  }).observe(story);
  else visible = true;
  if ('ResizeObserver' in window) new ResizeObserver(align).observe(canvas);
  document.fonts.ready.then(align);
  update(); align();
})();
