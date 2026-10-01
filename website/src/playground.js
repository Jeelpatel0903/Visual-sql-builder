(() => {
  const tabs = [...document.querySelectorAll('.preview-tabs [role="tab"]')];
  document.querySelector('.preview-tabs').hidden = false;
  function activate(tab, focus = false) {
    tabs.forEach(item => {
      const selected = item === tab;
      item.setAttribute('aria-selected', String(selected));
      item.tabIndex = selected ? 0 : -1;
      document.getElementById(item.getAttribute('aria-controls')).hidden = !selected;
    });
    if (focus) tab.focus();
  }
  tabs.forEach((tab, index) => {
    tab.addEventListener('click', () => activate(tab));
    tab.addEventListener('keydown', event => {
      let next;
      if (event.key === 'ArrowRight') next = (index + 1) % tabs.length;
      if (event.key === 'ArrowLeft') next = (index + tabs.length - 1) % tabs.length;
      if (event.key === 'Home') next = 0;
      if (event.key === 'End') next = tabs.length - 1;
      if (next !== undefined) { event.preventDefault(); activate(tabs[next], true); }
    });
  });
  const columns = {
    name: { label: 'CustomerName', sql: 'c.CustomerName', type: 'varchar' },
    city: { label: 'City', sql: 'c.City', type: 'varchar' },
    total: { label: 'Total', sql: 'o.Total', type: 'decimal' }
  };
  const rows = [
    { name: 'Alex Morgan', city: 'London', total: 249 },
    { name: 'Sam Rivera', city: 'Bristol', total: 128.5 },
    { name: 'Jamie Chen', city: 'Manchester', total: 375 }
  ];
  const workspace = document.querySelector('#sql-demo');
  const controls = [...document.querySelectorAll('[name="demo-column"]')];
  const filter = document.querySelector('#demo-filter');
  const status = document.querySelector('#query-status');
  const copy = document.querySelector('#query-copy');
  let query = '';
  let revision = 0;
  document.querySelector('.playground-controls').hidden = false;
  function cell(tag, value) {
    const element = document.createElement(tag);
    element.textContent = value;
    if (tag === 'th') element.scope = 'col';
    return element;
  }
  function update() {
    revision++;
    workspace.classList.add('interactive-query');
    const selected = controls.filter(input => input.checked).map(input => input.value);
    const records = filter.value === 'all' ? rows : rows.filter(row => row.total >= Number(filter.value));
    query = selected.length ? `SELECT\n  ${selected.map(key => columns[key].sql).join(',\n  ')}\nFROM dbo.Customers AS c\nINNER JOIN dbo.Orders AS o\n  ON c.CustomerID = o.CustomerID${filter.value === 'all' ? '' : `\nWHERE o.Total >= ${filter.value}`};` : '';
    const code = workspace.querySelector('pre code');
    code.replaceChildren();
    (query || '-- Select at least one column to build a query.').split('\n').forEach((line, index) => {
      const span = document.createElement('span'); span.className = 'sql-line';
      const number = document.createElement('span'); number.className = 'ln'; number.textContent = index + 1;
      span.append(number, document.createTextNode(line)); code.append(span);
    });
    const head = document.createElement('tr'); head.append(cell('th', '#'));
    selected.forEach(key => head.append(cell('th', columns[key].label)));
    workspace.querySelector('thead').replaceChildren(head);
    const body = workspace.querySelector('tbody'); body.replaceChildren();
    if (selected.length && records.length) records.forEach((row, index) => {
      const tr = document.createElement('tr'); tr.append(cell('td', index + 1));
      selected.forEach(key => tr.append(cell('td', key === 'total' ? row[key].toFixed(2) : row[key]))); body.append(tr);
    });
    else {
      const tr = document.createElement('tr'); const td = cell('td', selected.length ? 'No sample orders match this filter. Try All orders.' : 'Select a column above to preview sample results.');
      td.colSpan = Math.max(1, selected.length + 1); tr.append(td); body.append(tr);
    }
    const count = selected.length ? records.length : 0;
    workspace.querySelector('.count-pill').textContent = `${count} rows`;
    status.textContent = `${selected.length} columns selected · ${count} sample rows. No database connection.`;
    copy.disabled = !selected.length;
    [['.demo-customers > div:nth-child(3)', 'name'], ['.demo-customers > div:nth-child(4)', 'city'], ['.demo-orders > div:nth-child(4)', 'total']].forEach(([selector, key]) => {
      const row = workspace.querySelector(selector); const active = selected.includes(key);
      row.classList.toggle('highlight-field', active);
      row.firstElementChild.className = active ? 'field-check' : 'empty-check';
      row.firstElementChild.textContent = active ? '✓' : '';
    });
  }
  controls.forEach(input => input.addEventListener('change', update));
  filter.addEventListener('change', update);
  function reset() {
    controls.forEach(input => { input.checked = input.value !== 'city'; });
    filter.value = 'all'; update();
  }
  document.querySelector('#query-reset').addEventListener('click', reset);
  document.querySelector('#demo-replay').addEventListener('click', () => { reset(); workspace.classList.remove('interactive-query'); });
  copy.addEventListener('click', async () => {
    const snapshot = revision;
    try {
      if (!navigator.clipboard) throw new Error('Clipboard unavailable');
      await navigator.clipboard.writeText(query);
      if (revision === snapshot) status.textContent = 'SQL copied. This query uses the illustrative Customers and Orders schema.';
    } catch {
      status.textContent = 'Clipboard unavailable. Select and copy the SQL from the preview.';
      const range = document.createRange(); range.selectNodeContents(workspace.querySelector('pre code'));
      const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
    }
  });
  const schema = {
    Customers: [['CustomerID', 'int', 'Primary'], ['CustomerName', 'varchar', '—'], ['City', 'varchar', '—']],
    Orders: [['OrderID', 'int', 'Primary'], ['CustomerID', 'int', 'Foreign → Customers'], ['Total', 'decimal', '—']]
  };
  document.querySelectorAll('[data-schema]').forEach(button => button.addEventListener('click', () => {
    const name = button.dataset.schema;
    document.querySelectorAll('[data-schema]').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
    document.querySelector('#schema-name').textContent = `dbo.${name}`;
    document.querySelector('#schema-summary').textContent = name === 'Customers' ? 'One customer can have many orders.' : 'Each order references a customer through CustomerID.';
    document.querySelector('#schema-columns').replaceChildren(...schema[name].map(values => {
      const tr = document.createElement('tr'); values.forEach(value => tr.append(cell('td', value))); return tr;
    }));
  }));
  reset();
  workspace.classList.remove('interactive-query');
})();
