(() => {
  const el = name => document.getElementById('lab-' + name);
  const panel = document.getElementById('notes-lab');
  const endpoint = '/api/notes/lab';
  const group = r => r.label + ' · ' + r.build;
  const pages = values => values === null ? 'Unlabelled' : values.join(', ') || '—';
  const score = n => n == null ? '—' : n.toFixed(3);
  const post = (path, body) => api(endpoint + path, {method:'POST', body:JSON.stringify(body)});
  const report = value => { el('message').textContent = value; };
  const fail = error => report(error.message);
  let runs = [], selected, generation = 0, replaying = false;
  const visible = () => runs.filter(r => !el('group').value || group(r) === el('group').value);
  const unique = rows => Array.from(new Map([...rows].reverse().map(r => [r.case, r])).values()).reverse();

  function table(name, headers, rows, active) {
    const t = makeNode('table');
    const head = t.createTHead().insertRow();
    headers.forEach(h => head.append(makeNode('th', h)));
    const body = t.createTBody();
    rows.forEach((values, i) => {
      const tr = body.insertRow();
      if (active?.(i)) tr.className = 'active';
      values.forEach(v => tr.insertCell().append(v ?? '—'));
    });
    el(name).replaceChildren(t);
  }

  function renderHistory() {
    const list = visible();
    el('stats').textContent = list.length + ' runs · ' + unique(list).length + ' distinct cases · ' +
      list.filter(r => r.expected !== null).length + ' labelled runs';
    el('export').hidden = !list.length;
    el('export').href = endpoint + '/export.xlsx' +
      (el('group').value ? '?group=' + encodeURIComponent(el('group').value) : '');
    el('replay').disabled = replaying || !el('group').value || !list.length;
    table('history', ['Experiment', 'Question', 'Cited', 'Diagnosis'], list.map(r => {
      const btn = makeNode('button', r.question, 'lab-link');
      btn.type = 'button';
      btn.onclick = () => show(r.id).catch(fail);
      return [group(r), btn, pages(r.cited), r.diagnosis];
    }), i => list[i].id === selected);
  }

  async function show(id) {
    const ticket = ++generation;
    el('run').hidden = true;
    selected = id;
    renderHistory();
    if (!id) return;
    const {row:r} = await api(endpoint + '/' + id);
    if (ticket !== generation) return;
    el('question').textContent = r.question;
    el('reference').textContent = r.sample ? [r.sample.id, r.sample.category, r.sample.expected_answer].join(' · ') : '';
    el('meta').textContent = [group(r), new Date(r.time).toLocaleString(), r.topic,
      r.candidates[0]?.source_file || r.chapter, r.backend, r.fusion,
      'Search ' + r.retrieval_ms + ' ms', 'Answer ' + r.answer_ms + ' ms'].join(' · ');
    const audit = r.topic_audit;
    el('topic-audit').textContent = audit ? [
      'Knowledge point: ' + r.topic, audit.reason, 'Question-only pages: ' + pages(audit.original),
      'Assisted pages: ' + pages(audit.assisted), 'Additional search: ' + (audit.extra_search ? 'yes' : 'no'),
      ...(audit.effective !== r.question ? ['Resolved question: ' + audit.effective] : [])
    ].join(' · ') : 'Previous version · question-only retrieval';
    el('gold').value = r.expected === null ? '' : r.expected.join(', ') || 'none';
    el('diagnosis').textContent = r.diagnosis + ' · Pool ' + r.pool.length + ' → Candidates ' +
      r.pages.length + ' → Cited pages ' + pages(r.cited);
    const variants = uniqueGroups(r);
    table('compare', ['Latest per experiment', 'Top 8 pages', 'Cited', 'Recall@8', 'Citation recall'],
      variants.map(v => [group(v), pages(v.pages), pages(v.cited), score(v.recall), score(v.citation_recall)]),
      i => variants[i].id === id);
    table('candidates', ['Rank','Page','Lexical','Semantic','Relevance','Selection','Topic rank score','Cited'], r.candidates.map(c => {
      const detail = makeNode('details');
      detail.append(makeNode('summary', 'p. ' + c.page), makeNode('strong', c.section), makeNode('p', c.excerpt));
      return [c.reference_id, detail, score(c.lexical), score(c.semantic), score(c.score), score(c.selection), score(c.topic_rank_score), c.cited ? 'Yes' : 'No'];
    }), i => r.candidates[i].cited);
    const ranks = new Map(r.candidates.map(c => [c.chunk_id, c.reference_id]));
    table('pool', ['Rank','Page','Relevance','Top 8 rank'], r.pool.map((c,i) =>
      [i+1, c.page, score(c.relevance), ranks.get(c.chunk_id)]));
    el('evidence').replaceChildren(makeNode('strong', r.method + ' · ' + r.status));
    r.sentences.forEach(s => el('evidence').append(makeNode('p',
      'p. ' + r.pages[s.ref-1] + ' · ' + score(s.score) + ' — ' + s.text)));
    for (const d of r.decisions || []) {
      if (d.hits) {
        const info = makeNode('details');
        info.append(makeNode('summary', (d.kept ? 'Kept #' + d.order : 'Dropped') +
          ' · p. ' + r.pages[d.ref-1] + ' · ' + score(d.score) + ' · ' + d.reason));
        info.append(makeNode('p', 'Coverage ' + score(d.coverage) + ' · Quality adjustment ' +
          score(d.quality) + ' · Topic bonus ' + score(d.topic_bonus) + ' · Utility ' + score(d.utility)));
        info.append(makeNode('p', 'Matched terms: ' + pages(d.hits) + ' · Focus: ' +
          pages(d.focus) + ' · New terms: ' + pages(d.gain)));
        if (!d.kept) info.append(makeNode('p', d.text));
        el('evidence').append(info);
        continue;
      }
      el('evidence').append(makeNode('div', (d.kept ? 'Kept' : 'Dropped') +
        ' · p. ' + r.pages[d.ref-1] + ' · ' + score(d.score) + ' · ' + d.reason +
        (d.kept ? '' : ' — ' + d.text)));
    }
    el('answer').textContent = r.answer;
    el('run').hidden = false;
  }

  function uniqueGroups(r) {
    const seen = new Set();
    return runs.filter(v => v.case === r.case && !seen.has(group(v)) && seen.add(group(v)));
  }

  async function refresh(id, filter = el('group').value) {
    const data = await api(endpoint);
    runs = data.rows;
    el('group').replaceChildren(new Option('All experiments', ''));
    for (const name of new Set(runs.map(group))) el('group').add(new Option(name, name));
    el('group').value = filter;
    await show(id || visible()[0]?.id);
  }

  el('group').onchange = () => show(visible()[0]?.id).catch(fail);
  el('save').onclick = async () => {
    const raw = el('gold').value.trim().toLowerCase();
    const values = raw.split(/[,，\s]+/);
    if (raw && raw !== 'none' && !values.every(v => /^\d+$/.test(v) && +v > 0 && +v <= 100000))
      return report('Use page numbers like 12, 17 or none.');
    try {
      await post('/' + selected + '/expected', {pages: !raw ? null : raw === 'none' ? [] : values.map(Number)});
      await refresh(selected);
      report('Expected pages saved across versions.');
    } catch (error) { fail(error); }
  };
  el('replay').onclick = async () => {
    const label = el('target').value.trim();
    const cases = unique(visible());
    if (!label || label === cases[0].label) return report('Enter a different experiment label.');
    replaying = true;
    el('replay').disabled = true;
    el('group').disabled = true;
    let count = 0, failures = 0;
    try {
      for (const r of cases) {
        report('Running ' + (++count) + ' / ' + cases.length);
        try { await post('/' + r.id + '/replay', {label}); }
        catch (error) { failures++; }
      }
      await refresh(null, failures === count ? el('group').value : label + ' · ' + panel.dataset.build);
      report('Replay complete · ' + (count - failures) + ' saved · ' + failures + ' failed.');
    } catch (error) { fail(error); }
    finally { replaying = false; el('group').disabled = false; renderHistory(); }
  };
  el('import').onclick = async () => {
    const status = el('progress');
    const file = el('json').files[0], label = el('label').value.trim();
    if (!file || !label || file.size > 2000000) {
      status.textContent = 'Select a JSON file under 2 MB and enter a new label.';
      return;
    }
    el('import').disabled = true;
    try {
      const dataset = JSON.parse(await file.text());
      status.textContent = 'Checking PDF and running ' + (dataset.cases?.length || 0) + ' local cases…';
      const result = await post('/import', {dataset, label});
      status.textContent = result.count + ' saved · ' + result.exact + ' exact page sets · ' + result.file;
      await refresh(null, result.group);
      el('export').click();
    } catch (error) { status.textContent = error.message; }
    finally { el('import').disabled = false; }
  };
  const tag = el('tag');
  tag.value = localStorage.getItem('notes-lab-tag') || '';
  tag.oninput = () => localStorage.setItem('notes-lab-tag', tag.value);
  panel.open = localStorage.getItem('notes-lab-open') === 'yes';
  panel.ontoggle = () => localStorage.setItem('notes-lab-open', panel.open ? 'yes' : 'no');
  document.getElementById('notes-form').addEventListener('lab-saved', event => {
    report('');
    refresh(event.detail, '').catch(fail);
  });
  refresh().catch(fail);
})();
