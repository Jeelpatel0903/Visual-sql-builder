// Progressive enhancement: all product content and release links are static HTML.
document.documentElement.classList.add('js');
document.body.classList.add('js-enabled');
document.querySelector('#year').textContent = new Date().getFullYear();

const menu = document.querySelector('.menu-toggle');
const nav = document.querySelector('#main-nav');
function closeMenu(returnFocus = false) {
  nav.classList.remove('is-open');
  menu.setAttribute('aria-expanded', 'false');
  menu.setAttribute('aria-label', 'Open navigation');
  if (returnFocus) menu.focus();
}
menu.addEventListener('click', () => {
  const open = menu.getAttribute('aria-expanded') !== 'true';
  nav.classList.toggle('is-open', open);
  menu.setAttribute('aria-expanded', String(open));
  menu.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation');
});
nav.addEventListener('click', event => { if (event.target.closest('a')) closeMenu(); });
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && menu.getAttribute('aria-expanded') === 'true') closeMenu(true);
});
document.addEventListener('click', event => {
  if (!event.target.closest('.header-inner')) closeMenu();
});
matchMedia('(min-width: 761px)').addEventListener('change', () => closeMenu());

const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
const reveals = document.querySelectorAll('.reveal');
if ('IntersectionObserver' in window) {
  const revealObserver = new IntersectionObserver(entries => {
    entries.forEach(entry => {
      if (entry.isIntersecting) {
        entry.target.classList.add('visible');
        revealObserver.unobserve(entry.target);
      }
    });
  }, { threshold: 0.07 });
  reveals.forEach(element => revealObserver.observe(element));
} else {
  reveals.forEach(element => element.classList.add('visible'));
}

// Native hash navigation preserves direct links and browser history.
const links = [...nav.querySelectorAll('a')];
const sections = links.map(link => document.querySelector(link.hash));
let scrollQueued = false;
function updateActiveSection() {
  let active = null;
  for (const section of sections) {
    const box = section.getBoundingClientRect();
    if (box.top <= 170 && box.bottom > 170) active = section.id;
  }
  links.forEach(link => {
    if (link.hash === `#${active}`) link.setAttribute('aria-current', 'location');
    else link.removeAttribute('aria-current');
  });
  scrollQueued = false;
}
window.addEventListener('scroll', () => {
  if (!scrollQueued) { scrollQueued = true; requestAnimationFrame(updateActiveSection); }
}, { passive: true });
window.addEventListener('hashchange', updateActiveSection);
updateActiveSection();

const demo = document.querySelector('#sql-demo');
const pause = document.querySelector('#demo-pause');
const replay = document.querySelector('#demo-replay');
const heroArt = document.querySelector('.hero-art');
// One plane for the tables and connector keeps the relationship attached in 3D.
const heroScene = document.createElement('div');
heroScene.className = 'hero-scene';
heroScene.append(...heroArt.childNodes);
heroArt.append(heroScene);
let userPaused = false;
let demoVisible = false;
let heroVisible = true;
// Site-wide preference for decorative loops (background, hero particles, orbits, pulses).
const motionToggle = document.querySelector('.motion-toggle');
const heroSvg = heroArt.querySelector('.hero-connections');
let motionPaused = false;
try { motionPaused = localStorage.getItem('vsb-motion') === 'paused'; } catch { /* Storage can be unavailable. */ }
function syncMotion() {
  const staticMode = reducedMotion.matches;
  document.documentElement.classList.toggle('motion-paused', motionPaused);
  motionToggle.hidden = staticMode;
  motionToggle.setAttribute('aria-pressed', String(motionPaused));
  motionToggle.setAttribute('aria-label', motionPaused ? 'Play motion' : 'Pause motion');
  motionToggle.title = motionToggle.querySelector('span').textContent = motionToggle.getAttribute('aria-label');
  motionToggle.querySelector('use').setAttribute('href', motionPaused ? '#i-play' : '#i-pause');
  demo.classList.toggle('motion-static', staticMode);
  demo.classList.toggle('animation-paused', userPaused || !demoVisible || document.hidden);
  const heroPaused = !heroVisible || document.hidden || userPaused || motionPaused || staticMode;
  heroArt.classList.toggle('animation-paused', heroPaused);
  if (heroSvg.pauseAnimations) heroPaused ? heroSvg.pauseAnimations() : heroSvg.unpauseAnimations();
  pause.innerHTML = userPaused ? 'Play <span aria-hidden="true">▷</span>' : 'Pause <span aria-hidden="true">Ⅱ</span>';
  pause.setAttribute('aria-label', userPaused ? 'Play demonstration' : 'Pause demonstration');
  document.querySelector('.demo-controls').hidden = staticMode;
}
demo.classList.add('demo-running');
pause.addEventListener('click', () => { userPaused = !userPaused; syncMotion(); });
// Small screens have no header room: the toggle joins the navigation menu.
const compactHeader = matchMedia('(max-width: 760px)');
function placeMotionToggle() {
  if (compactHeader.matches) nav.append(motionToggle);
  else document.querySelector('.header-download').before(motionToggle);
}
compactHeader.addEventListener('change', placeMotionToggle);
placeMotionToggle();
motionToggle.addEventListener('click', () => {
  motionPaused = !motionPaused;
  try { localStorage.setItem('vsb-motion', motionPaused ? 'paused' : 'playing'); } catch { /* Preference lasts for this page only. */ }
  syncMotion();
});
replay.addEventListener('click', () => {
  demo.classList.remove('demo-running');
  void demo.offsetWidth;
  userPaused = false;
  demo.classList.add('demo-running');
  syncMotion();
});
if ('IntersectionObserver' in window) {
  const motionObserver = new IntersectionObserver(entries => {
    entries.forEach(entry => {
      if (entry.target === demo) demoVisible = entry.isIntersecting;
      else heroVisible = entry.isIntersecting;
    });
    syncMotion();
  }, { threshold: 0.05 });
  motionObserver.observe(demo);
  motionObserver.observe(heroArt);
} else demoVisible = true;
reducedMotion.addEventListener('change', syncMotion);
document.addEventListener('visibilitychange', syncMotion);
syncMotion();

// Keep the illustrative join attached to CustomerID at every responsive size.
function alignJoin(container, sourceSelector, targetSelector, svgSelector) {
  const rect = container.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const source = container.querySelector(sourceSelector).getBoundingClientRect();
  const target = container.querySelector(targetSelector).getBoundingClientRect();
  const svg = container.querySelector(svgSelector);
  const x1 = source.right - rect.left;
  const y1 = source.top + source.height / 2 - rect.top;
  const x2 = target.left - rect.left;
  const y2 = target.top + target.height / 2 - rect.top;
  const middle = (x1 + x2) / 2;
  const radius = Math.max(0, Math.min(12, (x2 - x1) / 4));
  svg.setAttribute('viewBox', `0 0 ${rect.width} ${rect.height}`);
  const d = `M${x1} ${y1}H${middle - radius}Q${middle} ${y1} ${middle} ${y1 + radius}V${y2 - radius}Q${middle} ${y2} ${middle + radius} ${y2}H${x2}`;
  svg.querySelectorAll('path').forEach(path => path.setAttribute('d', d));
  svg.querySelectorAll('animateMotion').forEach(motion => motion.setAttribute('path', d));
  // Endpoint markers (and their pulse rings) alternate source/target; particles follow the path instead.
  svg.querySelectorAll(':scope > circle').forEach((circle, index) => {
    circle.setAttribute('cx', index % 2 ? x2 : x1);
    circle.setAttribute('cy', index % 2 ? y2 : y1);
  });
}
function alignDiagrams() {
  // Measure in the unprojected plane; never feed projected coordinates back into SVG.
  heroScene.style.transform = 'none';
  alignJoin(heroArt, '.customers > div:nth-child(2)', '.orders > div:nth-child(3)', '.hero-connections');
  heroScene.style.removeProperty('transform');
  alignJoin(document.querySelector('.demo-canvas'), '.demo-customers > div:nth-child(2)', '.demo-orders > div:nth-child(3)', '.demo-connector');
}
if ('ResizeObserver' in window) {
  const diagramObserver = new ResizeObserver(alignDiagrams);
  diagramObserver.observe(heroArt);
  diagramObserver.observe(document.querySelector('.demo-canvas'));
} else window.addEventListener('resize', alignDiagrams);
document.fonts.ready.then(alignDiagrams);
// The hero tables fly in; re-measure the join once they have landed.
function finishIntro() {
  if (heroArt.dataset.intro === 'done') return;
  heroArt.dataset.intro = 'done';
  alignDiagrams();
}
heroArt.addEventListener('animationend', event => {
  if (event.target.closest('.floating-table')) alignDiagrams();
  if (event.target.matches('.orders > div:last-child')) finishIntro();
});
setTimeout(finishIntro, reducedMotion.matches ? 0 : 2200);

// Pointer-driven motion only: no render loop runs while the scene is settled.
const finePointer = matchMedia('(hover: hover) and (pointer: fine)');
const tiltControllers = [];
function attachTilt(surface, layer, strength) {
  let frame = 0;
  let x = 0, y = 0, targetX = 0, targetY = 0;
  let bounds;
  layer.dataset.tilt = '';
  const enabled = () => finePointer.matches && !reducedMotion.matches && !document.hidden && !userPaused;
  function paint() {
    layer.style.setProperty('--tilt-x', `${(-y * strength).toFixed(3)}deg`);
    layer.style.setProperty('--tilt-y', `${(x * strength).toFixed(3)}deg`);
    layer.style.setProperty('--light-x', `${50 + x * 35}%`);
    layer.style.setProperty('--light-y', `${50 + y * 35}%`);
    layer.style.setProperty('--hover-depth', Math.min(1, Math.abs(x) + Math.abs(y)).toFixed(3));
  }
  function tick() {
    x += (targetX - x) * 0.13;
    y += (targetY - y) * 0.13;
    if (Math.abs(targetX - x) + Math.abs(targetY - y) < 0.002) {
      x = targetX; y = targetY; frame = 0; paint(); return;
    }
    paint();
    frame = requestAnimationFrame(tick);
  }
  function schedule() { if (!frame) frame = requestAnimationFrame(tick); }
  function reset(immediate = false) {
    // Scroll/resize move the surface, so measure again on the next pointer move.
    bounds = null;
    if (!frame && x === 0 && y === 0 && targetX === 0 && targetY === 0) return;
    targetX = targetY = 0;
    layer.classList.remove('tilt-active');
    if (immediate) {
      cancelAnimationFrame(frame); frame = 0; x = y = 0; paint();
    } else schedule();
  }
  surface.addEventListener('pointerenter', event => {
    if (!enabled() || event.pointerType === 'touch') return;
    bounds = surface.getBoundingClientRect();
  });
  surface.addEventListener('pointermove', event => {
    if (!enabled() || event.pointerType === 'touch') return;
    bounds ??= surface.getBoundingClientRect();
    targetX = Math.max(-1, Math.min(1, (event.clientX - bounds.left) / bounds.width * 2 - 1));
    targetY = Math.max(-1, Math.min(1, (event.clientY - bounds.top) / bounds.height * 2 - 1));
    layer.classList.add('tilt-active');
    schedule();
  }, { passive: true });
  surface.addEventListener('pointerleave', () => { bounds = null; reset(); });
  surface.addEventListener('pointercancel', () => reset(true));
  tiltControllers.push({ reset });
}
attachTilt(heroArt, heroScene, 12);
document.querySelectorAll('.feature-card').forEach(card => attachTilt(card, card, 4));
function resetTilts() { tiltControllers.forEach(controller => controller.reset(true)); }
reducedMotion.addEventListener('change', resetTilts);
finePointer.addEventListener('change', resetTilts);
document.addEventListener('visibilitychange', resetTilts);
window.addEventListener('blur', resetTilts);
window.addEventListener('resize', resetTilts);
window.addEventListener('scroll', resetTilts, { passive: true });
pause.addEventListener('click', resetTilts);
