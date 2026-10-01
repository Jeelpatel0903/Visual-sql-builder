(() => {
  const groups = JSON.parse(document.querySelector('#feature-catalog').textContent);
  for (const group of groups) {
    const panel = document.querySelector(`#panel-${group.id}`);
    let active = group.tools[0];
    function render(result = false) {
      panel.querySelector('[data-tool-name]').textContent = active.name;
      panel.querySelector('[data-tool-description]').textContent = active.description;
      panel.querySelector('[data-tool-condition]').textContent = active.condition;
      panel.querySelector('.tool-screen').dataset.toolKind = active.kind;
      panel.querySelector('[data-tool-action]').textContent = active.action;
      const lines = result ? active.after : active.before;
      panel.querySelector('[data-tool-output]').replaceChildren(...lines.map((line, index) => {
        const p = document.createElement('p');
        if (active.kind === 'flow') {
          const number = document.createElement('span'); number.className = 'tool-step'; number.textContent = String(index + 1).padStart(2, '0');
          p.append(number);
        }
        p.append(document.createTextNode(line)); return p;
      }));
      panel.querySelector('[data-tool-status]').textContent = result ? 'Example updated. This is a simulation; no SQL, provider call, or persistent action occurred.' : 'Ready to explore. No database, provider, or account is connected.';
      panel.querySelector('.tool-screen').classList.toggle('tool-result', result);
      panel.dataset.activeTool = active.id;
      panel.dataset.toolResult = String(result);
    }
    panel.querySelectorAll('[data-tool]').forEach(button => button.addEventListener('click', () => {
      active = group.tools.find(item => item.id === button.dataset.tool);
      panel.querySelectorAll('[data-tool]').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
      render();
    }));
    panel.querySelector('[data-tool-action]').addEventListener('click', () => render(true));
    panel.querySelector('[data-tool-reset]').addEventListener('click', () => render());
    render();
  }
})();
