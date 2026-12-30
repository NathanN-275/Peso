(function () {
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function enableRevealMotion() {
    const targets = document.querySelectorAll(
      '[data-reveal], .hero--compact .shell, .section > .shell, .diagram'
    );
    if (!targets.length || reduceMotion || !('IntersectionObserver' in window)) return;

    document.documentElement.classList.add('reveal-ready');
    targets.forEach((target) => target.classList.add('reveal'));

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          entry.target.classList.add('is-visible');
          observer.unobserve(entry.target);
        });
      },
      { rootMargin: '0px 0px -8% 0px', threshold: 0.08 }
    );

    targets.forEach((target) => observer.observe(target));
  }

  enableRevealMotion();

  const data = window.PESO_PROJECT_ACTIVITY;
  if (!data) return;

  const number = new Intl.NumberFormat();
  const shortDate = new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  });
  const longDate = new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });

  function setText(name, value) {
    document.querySelectorAll(`[data-activity="${name}"]`).forEach((element) => {
      element.textContent = value;
    });
  }

  setText('commits', number.format(data.activity.summary.commits));
  setText('active-days', number.format(data.activity.summary.activeDays));
  setText('file-changes', number.format(data.activity.summary.fileChanges));
  setText('system-count', number.format(data.activity.systems.length));
  setText('open-issues', data.issues.available ? number.format(data.issues.open.length) : '—');
  setText('closed-issues', data.issues.available ? number.format(data.issues.recentlyClosed.length) : '—');
  setText('window-days', number.format(data.window.days));
  setText('branch', data.repository.branch);
  setText('generated-at', longDate.format(new Date(data.generatedAt)));

  document.querySelectorAll('[data-repository-link]').forEach((link) => {
    link.href = data.repository.url;
  });

  const calendar = document.getElementById('commit-calendar');
  if (calendar && data.activity.daily) {
    const end = new Date(data.window.endsAt);
    const detail = document.getElementById('calendar-detail');
    for (let i = data.window.days - 1; i >= 0; i--) {
      const date = new Date(end.getTime() - i * 86400000);
      const count = data.activity.daily[date.toISOString().slice(0, 10)] || 0;
      const cell = document.createElement('span');
      const label = `${shortDate.format(date)} · ${count} ${count === 1 ? 'commit' : 'commits'}`;
      cell.setAttribute('role', 'img');
      cell.setAttribute('aria-label', label);
      cell.dataset.level = Math.min(4, Math.ceil(Math.log2(count + 1)));
      cell.addEventListener('pointerenter', () => { detail.textContent = label; });
      cell.addEventListener('click', () => { detail.textContent = label; });
      calendar.appendChild(cell);
    }
  }
  const issueGrid = document.querySelector('.journal .issue-grid');
  if (issueGrid && data.issues.available) issueGrid.hidden = false;

  const focusBars = document.getElementById('focus-bars');
  if (focusBars) {
    const systems = data.activity.systems.slice(0, 7);
    const maximum = Math.max(1, ...systems.map((system) => system.fileChanges));

    for (const system of systems) {
      const row = document.createElement('div');
      row.className = 'focus-bar';

      const top = document.createElement('div');
      top.className = 'focus-bar__top';
      const label = document.createElement('span');
      label.textContent = system.name;
      const value = document.createElement('span');
      value.textContent = `${number.format(system.fileChanges)} touches`;
      top.append(label, value);

      const track = document.createElement('div');
      track.className = 'focus-bar__track';
      const fill = document.createElement('div');
      fill.className = 'focus-bar__fill';
      fill.style.width = `${Math.max(3, Math.round((system.fileChanges / maximum) * 100))}%`;
      track.appendChild(fill);

      row.append(top, track);
      focusBars.appendChild(row);
    }
  }

  function renderIssues(listId, issues, emptyText) {
    const list = document.getElementById(listId);
    if (!list) return;

    if (!data.issues.available || issues.length === 0) {
      const item = document.createElement('li');
      item.className = 'issue-item--empty';
      item.textContent = data.issues.available ? emptyText : 'Issue data will appear after the next Pages build.';
      list.appendChild(item);
      return;
    }

    for (const issue of issues.slice(0, 6)) {
      const item = document.createElement('li');
      item.className = 'issue-item';
      const link = document.createElement('a');
      link.href = issue.url;
      link.target = '_blank';
      link.rel = 'noreferrer';

      const issueNumber = document.createElement('span');
      issueNumber.className = 'issue-number';
      issueNumber.textContent = `#${issue.number}`;
      const title = document.createElement('span');
      title.textContent = issue.title;
      const arrow = document.createElement('span');
      arrow.className = 'issue-arrow';
      arrow.setAttribute('aria-hidden', 'true');
      arrow.textContent = '↗';
      link.append(issueNumber, title, arrow);
      item.appendChild(link);
      list.appendChild(item);
    }
  }

  renderIssues('open-issue-list', data.issues.open, 'No open issues.');
  renderIssues('closed-issue-list', data.issues.recentlyClosed, 'No issues closed in this window.');
})();
