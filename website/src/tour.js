(() => {
  const stage = document.querySelector('.tour-stage');
  const cursor = stage.querySelector('.tour-cursor');
  const toggle = stage.querySelector('#tour-toggle');
  const toolbar = stage.querySelector('.tour-toolbar');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const query = document.querySelector('#sql-demo');
  let playing = !reduced.matches, visible = false, frame = 0, previous = 0;
  let step = 0, elapsed = 0, applied = false, initialized = false;
  let x = 35, y = 85, fromX = x, fromY = y, destination;
  const choose = value => () => {
    const select = stage.querySelector('#demo-filter'); select.value = value;
    select.dispatchEvent(new Event('change', { bubbles: true }));
  };
  const steps = [
    ['Build a query', 'Start with customer names and order totals.', '#query-reset'],
    ['Choose your columns', 'Add City. The SQL and results update together.', '[name="demo-column"][value="city"]'],
    ['Read the generated SQL', 'Three selected fields, one clear relationship.', '.demo-code'],
    ['Filter your results', 'Show only orders with a total of 200 or more.', '#demo-filter', choose('200')],
    ['See the answer', 'Two sample orders match. No database was contacted.', '.results-pane'],
    ['Explore the schema', 'Switch from writing a query to understanding its tables.', '#tab-schema'],
    ['Inspect Orders', 'CustomerID connects every order to its customer.', '[data-schema="Orders"]'],
    ['Inspect Customers', 'Follow the relationship back to the primary key.', '[data-schema="Customers"]'],
    ['Understand a procedure', 'See a sample procedure and its output lineage.', '#tab-procedure'],
    ['Trace an output', 'CustomerName comes from dbo.Customers.CustomerName.', '.lineage-list > div'],
    ['Return to your query', 'Your selected columns and filter are still here.', '#tab-query'],
    ['Start fresh', 'Reset the example. Then explore another workflow.', '#query-reset']
  ];
  const catalog = JSON.parse(document.querySelector('#feature-catalog').textContent);
  const chapters = [{ title: 'Query Builder', step: 0 }, { title: 'Schema Explorer', step: 5 }, { title: 'SP Viewer', step: 8 }];
  // Keep the original walkthrough, then visit every documented extra workspace.
  for (const group of catalog) {
    chapters.push({ title: group.name, step: steps.length });
    steps.push([group.name, 'Explore the available tools and their usage conditions.', `#tab-${group.id}`]);
    for (const tool of group.tools) {
      steps.push([tool.name, tool.description, `[data-tool="${tool.id}"]`]);
      steps.push([tool.name, 'Watch the sample action. Nothing is executed against a real system.', `#panel-${group.id} [data-tool-action]`]);
    }
  }
  steps.push(['Back to the canvas', 'Return to Query Builder before the walkthrough starts again.', '#tab-query']);
  stage.querySelector('#tour-count').textContent = `01 / ${steps.length}`;
  const jumpLabel = document.createElement('label'); jumpLabel.className = 'tour-jump'; jumpLabel.textContent = 'Jump to';
  const jump = document.createElement('select'); jump.id = 'tour-chapter'; jump.setAttribute('aria-label', 'Tour chapter');
  chapters.forEach(chapter => { const option = document.createElement('option'); option.value = chapter.step; option.textContent = chapter.title; jump.append(option); });
  jumpLabel.append(jump); toolbar.lastElementChild.prepend(jumpLabel);
  toolbar.hidden = false;
  function muteAnnouncements(auto) {
    stage.querySelector('#query-status').setAttribute('aria-live', auto ? 'off' : 'polite');
    stage.querySelector('.schema-detail').setAttribute('aria-live', auto ? 'off' : 'polite');
    stage.querySelectorAll('[data-tool-status]').forEach(status => status.setAttribute('aria-live', auto ? 'off' : 'polite'));
  }
  function controls() {
    toggle.textContent = playing ? 'Pause tour' : 'Play tour';
    toggle.disabled = reduced.matches;
    jump.disabled = reduced.matches;
    stage.querySelector('#tour-restart').disabled = reduced.matches;
    stage.classList.toggle('tour-playing', playing && !reduced.matches);
    cursor.hidden = !playing || !visible || document.hidden || reduced.matches;
    muteAnnouncements(playing);
    if (reduced.matches) stage.querySelector('#tour-caption').textContent = 'Reduced motion is on. Explore the tabs and controls at your own pace.';
  }
  function stop(manual = false) {
    playing = false; cancelAnimationFrame(frame); frame = 0; previous = 0;
    cursor.classList.remove('cursor-click'); controls();
    if (manual) stage.querySelector('#tour-caption').textContent = 'You’re in control. Play tour to restart the guided walkthrough.';
  }
  function prepare() {
    stage.querySelector('#tab-query').click(); stage.querySelector('#query-reset').click();
    query.classList.add('interactive-query');
    // Reserve the tallest panel at this width, including the expanded tool catalog.
    stage.style.minHeight = '';
    const queryHeight = stage.querySelector('#panel-query').offsetHeight;
    let tallest = queryHeight;
    stage.querySelectorAll('.preview-panel').forEach(panel => {
      const hidden = panel.hidden;
      if (hidden) {
        panel.style.position = 'absolute'; panel.style.visibility = 'hidden'; panel.style.width = '100%'; panel.hidden = false;
      }
      tallest = Math.max(tallest, panel.offsetHeight);
      if (hidden) {
        panel.hidden = true;
        panel.style.removeProperty('position'); panel.style.removeProperty('visibility'); panel.style.removeProperty('width');
      }
    });
    stage.style.minHeight = `${stage.offsetHeight + tallest - queryHeight + 30}px`;
    step = elapsed = 0; applied = false; destination = null; initialized = true;
    x = 35; y = 85; previous = 0;
  }
  function start() {
    if (reduced.matches) return;
    prepare(); playing = true; controls(); schedule();
  }
  function schedule() {
    if (playing && visible && !document.hidden && !frame) frame = requestAnimationFrame(tick);
  }
  function tick(now) {
    frame = 0;
    if (!playing || !visible || document.hidden) { previous = 0; return; }
    if (!initialized) prepare();
    const [title, caption, selector, action] = steps[step];
    if (!destination) {
      const target = stage.querySelector(selector);
      const a = target.getBoundingClientRect(), b = stage.getBoundingClientRect();
      destination = { x: a.left - b.left + Math.min(a.width * .6, 160), y: a.top - b.top + Math.min(a.height * .5, 75), target };
      fromX = x; fromY = y;
      stage.querySelector('#tour-task').textContent = title;
      stage.querySelector('#tour-caption').textContent = caption;
      stage.querySelector('#tour-count').textContent = `${String(step + 1).padStart(2, '0')} / ${steps.length}`;
      stage.dataset.tourStep = String(step + 1);
      jump.value = String(chapters.filter(chapter => chapter.step <= step).at(-1).step);
    }
    if (previous) elapsed += Math.min(80, now - previous);
    previous = now;
    const progress = Math.min(1, elapsed / 850);
    const eased = 1 - Math.pow(1 - progress, 3);
    x = fromX + (destination.x - fromX) * eased;
    y = fromY + (destination.y - fromY) * eased;
    cursor.style.transform = `translate(${x}px, ${y}px)`;
    if (elapsed >= 950 && !applied) {
      applied = true;
      cursor.classList.add('cursor-click');
      if (action) action();
      else if (destination.target.matches('button,input')) destination.target.click();
    }
    if (elapsed > 1250) cursor.classList.remove('cursor-click');
    if (elapsed >= 3400) {
      step = (step + 1) % steps.length; elapsed = 0; destination = null; applied = false;
    }
    schedule();
  }
  toggle.addEventListener('click', () => playing ? stop() : start());
  stage.querySelector('#tour-restart').addEventListener('click', start);
  jump.addEventListener('change', () => {
    const targetStep = Number(jump.value);
    start(); step = targetStep; destination = null;
    // Chapter starts target a visible tab, even if the prior chapter was hidden.
  });
  // Real user input takes precedence; synthetic walkthrough clicks do not steal focus.
  for (const event of ['pointerdown', 'keydown', 'focusin']) stage.addEventListener(event, e => {
    if (e.isTrusted && !e.target.closest('.tour-toolbar')) stop(true);
  }, true);
  document.querySelector('#demo-pause').addEventListener('click', () => stop(true));
  if ('IntersectionObserver' in window) new IntersectionObserver(entries => {
    visible = entries[0].isIntersecting;
    if (!visible) { cancelAnimationFrame(frame); frame = 0; previous = 0; }
    controls(); schedule();
  }, { threshold: 0.08 }).observe(stage);
  else visible = true;
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { cancelAnimationFrame(frame); frame = 0; previous = 0; }
    controls(); schedule();
  });
  reduced.addEventListener('change', () => { if (reduced.matches) stop(); controls(); });
  window.addEventListener('resize', () => {
    destination = null; elapsed = 0;
    if (playing) prepare(); else stage.style.minHeight = '';
  });
  controls(); schedule();
})();
