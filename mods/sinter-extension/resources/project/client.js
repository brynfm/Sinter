(() => {
  'use strict';
  const host = acquireVsCodeApi();
  const el = id => document.getElementById(id);
  const narrow = matchMedia('(max-width: 720px)');
  const text = value => typeof value === 'string';
  const strings = list => Array.isArray(list) && list.every(text);
  const tools = new Set(['choose', 'codex', 'claude', 'pi', 'agy']);
  const statuses = new Set(['open', 'suggested', 'proven', 'tried', 'gap']);
  const core = ['Coordinator', 'Security', 'Backup', 'Tests'];
  let data, chosen, pending = false, finished = false;

  function validTiming(state) {
    if (!Array.isArray(state.core) || state.core.length !== core.length ||
        !core.every((role, i) => state.core[i] === role) || !Array.isArray(state.review)) return false;
    const seen = new Set();
    for (const entry of state.review) {
      if (!entry || !text(entry.role) || !entry.role.trim() || entry.role === core[0] ||
          seen.has(entry.role) || !text(entry.when) || !entry.when.trim()) return false;
      seen.add(entry.role);
    }
    return core.slice(1).every(role => seen.has(role));
  }

  function valid(state) {
    if (!text(state.revision) || !state.revision || !validTiming(state) ||
        !strings(state.skills) || !text(state.warning) || !Array.isArray(state.templates)) return false;
    const ids = new Set();
    for (const card of state.templates) {
      if (!card || !['id', 'label', 'group', 'stack', 'focus', 'first'].every(k => text(card[k])) ||
          !card.id.trim() || !card.label.trim() || ids.has(card.id) || !statuses.has(card.status) ||
          typeof card.organization !== 'boolean' || !strings(card.roles) || !strings(card.skills)) return false;
      ids.add(card.id);
    }
    return true;
  }

  // Group symbols are local geometry. An unfamiliar group gets its own initials.
  const shapes = new Map([
    ['general', 'M5 3h9l5 5v13H5z M14 3v5h5 M9 14h6 M12 11v6'],
    ['web', 'M2 5h20v14H2z M2 9h20 M6 7h.1 M9 7h.1 M6 13h5 M6 16h9'],
    ['game', 'M9 17l-3 3Q1 22 2 15l2-7q1-4 6-2h4q5-2 6 2l2 7q1 7-4 5l-3-3z M6 12h4 M8 10v4 M15 13h.2 M18 10h.2'],
    ['apps', 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z'],
    ['documents', 'M7 3h13v15H7z M4 6v15h13 M10 7h7 M10 10h7 M10 13h4'],
    ['media', 'M2 5h20v14H2z M10 9l5 3-5 3z M5 5v14 M19 5v14']
  ]);
  function symbol(card) {
    const mark = document.createElement('span');
    mark.className = 'symbol';
    mark.setAttribute('aria-hidden', 'true');
    const shape = shapes.get(card.group.toLowerCase());
    if (shape) {
      const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      const path = document.createElementNS(svg.namespaceURI, 'path');
      svg.setAttribute('viewBox', '0 0 24 24');
      path.setAttribute('d', shape);
      svg.append(path);
      mark.append(svg);
    } else {
      mark.textContent = card.label.trim().split(/\s+/).slice(0, 2).map(w => Array.from(w)[0]).join('').toUpperCase();
    }
    return mark;
  }

  function validateName() {
    const name = el('name').value;
    let issue = '';
    if (name && !/^[a-z][a-z0-9]*$/.test(name)) issue = 'Start with a–z. Use only lowercase letters a–z and digits 0–9.';
    else if (/^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/.test(name)) issue = 'Windows reserves this name. Choose another.';
    el('name').setAttribute('aria-invalid', String(!!issue));
    el('nameHint').textContent = issue;
    el('next').disabled = pending || !chosen || !!issue;
    return !issue;
  }

  function line(id, list) {
    const value = el(id);
    value.textContent = list.join(' · ');
    value.hidden = value.previousElementSibling.hidden = !list.length;
  }

  function showTiming(card) {
    const review = el('review');
    review.replaceChildren();
    function row(role, timing, optional) {
      const label = document.createElement('dt');
      const value = document.createElement('dd');
      label.textContent = role;
      if (optional) {
        const note = document.createElement('small');
        note.textContent = 'Optional';
        label.append(' ', note);
      }
      value.textContent = timing;
      review.append(label, value);
      return value;
    }
    const covered = new Set(data.core);
    for (const {role, when} of data.review) {
      row(role, when, !data.core.includes(role));
      covered.add(role);
    }
    const suggested = [...new Set(card.roles)].filter(role => !covered.has(role));
    if (suggested.length) row('Suggested roles', suggested.join(' · ')).id = 'roles';
  }

  function display(card) {
    chosen = card;
    el('plan').hidden = !card;
    validateName();
    if (!card) return;
    el('icon').replaceChildren(symbol(card));
    el('group').textContent = [card.organization ? 'Organization' : '', card.group,
      'Template status – ' + card.status].filter(Boolean).join('  ·  ');
    for (const [id, value] of [['title', card.label], ['focus', card.focus], ['first', card.first]]) {
      el(id).textContent = value;
    }
    el('first').parentElement.hidden = !card.first;
    showTiming(card);
    line('skills', data.skills);
    line('extras', card.skills);
    el('skillList').hidden = !el('skillList').querySelector('dd:not([hidden])');
  }

  function select(button, card, open) {
    for (const item of el('choices').children) {
      item.setAttribute('aria-pressed', String(item === button));
      item.tabIndex = narrow.matches || item === button ? 0 : -1;
    }
    display(card);
    if (open && narrow.matches) {
      el('picker').classList.add('detail');
      el('title').focus();
      el('picker').scrollIntoView({block: 'start'});
    }
  }

  function filter() {
    if (!data || pending) return;
    const q = el('search').value.trim().toLowerCase().split(/\s+/);
    const rows = data.templates.filter(card => {
      const terms = [card.label, card.group, card.stack, card.focus, card.first,
        ...card.roles, ...card.skills].join(' ').toLowerCase();
      return q.every(s => terms.includes(s));
    });
    const current = rows.find(c => c.id === chosen?.id) || rows[0];
    const list = el('choices');
    list.replaceChildren();
    el('count').textContent = String(rows.length);
    el('empty').hidden = !!rows.length;
    el('empty').textContent = data.templates.length ? 'No matches. Try a different word.' : 'No templates available.';
    for (const card of rows) {
      const button = document.createElement('button');
      const label = document.createElement('span');
      label.textContent = card.label;
      button.append(symbol(card), label);
      button.addEventListener('click', () => select(button, card, true));
      button.addEventListener('keydown', event => {
        const destination = {ArrowUp: button.previousElementSibling, ArrowDown: button.nextElementSibling,
          Home: list.firstElementChild, End: list.lastElementChild}[event.key];
        if (!(destination instanceof HTMLButtonElement) || event.altKey || event.ctrlKey || event.metaKey) return;
        event.preventDefault();
        if (!narrow.matches) destination.click();
        destination.focus();
      });
      list.append(button);
    }
    if (current) select(list.children[rows.indexOf(current)], current, false);
    else {
      el('picker').classList.remove('detail');
      display(null);
    }
  }
  function back() {
    el('picker').classList.remove('detail');
    el('choices').querySelector('[aria-pressed=true]')?.focus();
  }
  el('back').addEventListener('click', back);
  narrow.addEventListener('change', () => {
    const inPlan = el('plan').contains(document.activeElement);
    el('picker').classList.toggle('detail', narrow.matches && (inPlan || pending) && !!chosen);
    for (const button of el('choices').children) {
      button.tabIndex = narrow.matches || button.getAttribute('aria-pressed') === 'true' ? 0 : -1;
    }
  });
  el('plan').addEventListener('keydown', event => {
    if (event.key === 'Escape' && narrow.matches && event.target !== el('tool')) back();
  });
  el('search').addEventListener('input', filter);
  el('search').addEventListener('keydown', event => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      el('choices').querySelector('[aria-pressed=true]')?.focus();
    }
  });
  el('name').addEventListener('input', validateName);
  el('select').addEventListener('click', () => {
    el('prompt').focus();
    el('prompt').select();
  });

  function busy(waiting) {
    pending = waiting;
    el('picker').inert = waiting;
    el('progress').textContent = '';
    el('next').textContent = waiting ? 'Awaiting review…' : 'Choose folder…';
    validateName();
  }
  el('next').addEventListener('click', () => {
    const coordinator = el('tool').value;
    if (pending || finished || !data || !chosen || !tools.has(coordinator) || !validateName()) return;
    el('notice').textContent = '';
    busy(true);
    host.postMessage({kind: 'plan', revision: data.revision, template: chosen.id, name: el('name').value, coordinator});
  });

  window.addEventListener('message', ({data: msg}) => {
    if (!msg || finished) return;
    if (msg.kind === 'state') {
      busy(false);
      el('notice').textContent = '';
      if (!valid(msg)) {
        data = chosen = null;
        el('picker').hidden = true;
        el('warning').textContent = '';
        el('notice').textContent = 'Could not read the project templates.';
        return;
      }
      data = msg;
      el('warning').textContent = data.warning;
      el('picker').hidden = false;
      filter();
    } else if (msg.kind === 'error' || (pending && msg.kind === 'cancel')) {
      const restore = pending;
      busy(false);
      el('notice').textContent = msg.kind === 'error' ?
        (text(msg.text) && msg.text || 'The project could not be prepared.') : '';
      if (restore && msg.kind === 'cancel') el('next').focus();
      if (msg.kind === 'error') {
        el('notice').focus();
        el('notice').scrollIntoView({block: 'nearest'});
      }
    } else if (pending && msg.kind === 'created') {
      busy(false);
      el('picker').hidden = true;
      el('warning').textContent = '';
      finished = true;
      if (!text(msg.name) || !text(msg.prompt) || !msg.prompt.trim()) {
        el('notice').textContent = 'The first message is unavailable. Check the project folder.';
        return;
      }
      el('project').textContent = msg.name;
      const tool = el('tool');
      el('instruction').textContent = 'Open one Coordinator chat' +
        (tool.value === 'choose' ? '' : ' in ' + tool.selectedOptions[0].textContent) + ' for this project.';
      el('prompt').value = msg.prompt;
      el('done').hidden = false;
      el('project').focus();
    }
  });
  host.postMessage({kind: 'ready'});
})();
