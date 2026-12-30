// All answer and excerpt text is untrusted. Only the template supplies markup.
(() => {
  const form = document.querySelector('#notes-form');
  const answer = document.querySelector('#notes-answer');
  const sources = answer.querySelector('#notes-sources');
  const cards = answer.querySelector('#notes-citations');
  const template = document.querySelector('#notes-source-template');
  const explanation = answer.querySelector('#notes-explanation');
  const feedback = answer.querySelector('#notes-feedback');
  const webResult = answer.querySelector('#notes-web-result');
  const webTitle = webResult.querySelector('h2 span');
  const webContent = webResult.querySelector('.web-content');
  let webRequest = null;
  const toggles = answer.querySelectorAll('button[aria-expanded][aria-controls]');
  let recordId = null;

  // This is a reading aid only. It never affects retrieval or PDF processing.
  function hasMath(text) {
    const intent = /\b(?:formulas?|equations?|derivations?|integrals?|subscripts?|superscripts?)\b|公式|方程|求导|积分|推导/i;
    const markup = /\[MATH\]|\\(?:[([]|(?:frac|sqrt|sum|int|hat|left|begin|times|sigma|alpha|beta|phi)\b)/i;
    const notation = /[∑∏∫√±≤≥≈≠∞∂∇²³₀-₉]|[a-z\d)}\]\u0370-\u03ff]\s*=\s*\S|[a-z][_^](?:\{|\d)/i;
    return intent.test(text) || markup.test(text) || notation.test(text);
  }

  function renderSource(ref, showTip) {
    const card = template.content.firstElementChild.cloneNode(true);
    const filename = ref.source_file || 'Course material';
    const title = ref.section || ref.chapter || filename;
    const page = Number.isSafeInteger(Number(ref.page)) && Number(ref.page) > 0 ? Number(ref.page) : null;
    const url = answer.dataset.notesUrl + '/' + encodeURIComponent(recordId) + '/reference/' + encodeURIComponent(ref.reference_id);
    card.id = 'notes-ref-' + ref.reference_id;
    card.querySelector('.source-number').textContent = ref.reference_id;
    card.querySelector('h3').textContent = title;
    card.querySelector('.source-filename').textContent = title === filename ? '' : filename;
    const excerpt = ref.excerpt || '';
    // The parser sometimes includes the numbered heading at the start of the excerpt.
    const repeatsTitle = /^\d+\.\d+\s/.test(title) && excerpt.startsWith(title) &&
      /^\s+\S/.test(excerpt.slice(title.length));
    card.querySelector('.source-excerpt').textContent = repeatsTitle ? excerpt.slice(title.length).trimStart() : excerpt;

    const highlight = card.querySelector('.source-highlight');
    highlight.href = url;
    if (!ref.document_id) highlight.querySelector('span').textContent = 'View saved excerpt';
    const pdf = card.querySelector('.source-pdf');
    if (ref.document_id && /\.pdf$/i.test(filename)) {
      pdf.href = url + '?download=1' + (page ? '#page=' + page : '');
      pdf.querySelector('span').textContent = page ? 'Open PDF · p. ' + page : 'Open PDF';
      pdf.setAttribute('aria-label', 'Open ' + filename + (page ? ', page ' + page : '') + ' in a new tab');
      card.querySelector('.formula-tip').hidden = !showTip;
    } else {
      pdf.remove();
      const label = card.querySelector('.source-page');
      label.hidden = !page;
      if (page) label.textContent = 'Page ' + page;
    }
    cards.append(card);
  }

  function renderAnswer(data, query) {
    const refs = data.citations || [];
    const sections = data.sections || [];
    // A local extract can be the entire answer. Keep its original spelling once.
    const normalize = text => (text || '').replace(/\s+/g, ' ').trim();
    const sameExcerpt = refs.length === 1 && sections.length === 1 &&
      sections[0].kind === 'course' && sections[0].reference_ids?.includes(refs[0].reference_id) &&
      !!normalize(refs[0].excerpt) && normalize(sections[0].text) === normalize(refs[0].excerpt);
    const clarify = data.evidence_status === 'clarify';
    cards.replaceChildren();
    sources.hidden = !refs.length;
    answer.querySelector('#notes-sources-title').textContent = sameExcerpt ? 'Answer from course notes' :
      (refs.length === 1 ? 'Course source' : 'Course sources');
    answer.querySelector('#notes-jump').hidden = sameExcerpt;
    const mathQuery = hasMath(query.topic + ' ' + query.question);
    for (const ref of refs) {
      const mathSection = sections.some(s => s.reference_ids?.includes(ref.reference_id) && hasMath(s.text));
      renderSource(ref, mathQuery || mathSection || hasMath(ref.excerpt));
    }

    explanation.hidden = sameExcerpt;
    answer.querySelector('#notes-answer-title').textContent = clarify ? 'Could you clarify?' : 'Answer';
    const body = explanation.querySelector('.answer-text');
    body.replaceChildren();
    if (!sections.length) {
      body.append(makeNode('p', data.clarification_question || data.evidence_message || data.answer));
    } else if (!sameExcerpt) {
      for (const section of sections) {
        const part = makeNode('div', undefined, 'answer-section');
        if (section.kind !== 'course') {
          part.append(makeNode('h3', 'AI explanation outside the course notes'));
        }
        const paragraph = makeNode('p', section.text);
        for (const id of section.reference_ids || []) {
          if (!refs.some(ref => ref.reference_id === id)) continue;
          const jump = makeNode('a', '[' + id + ']', 'inline-source');
          jump.href = '#notes-ref-' + id;
          jump.setAttribute('aria-label', 'Go to course source ' + id);
          paragraph.append(document.createTextNode(' '), jump);
        }
        part.append(paragraph);
        body.append(part);
      }
    }
    renderCoverage(data);
  }

  function renderCoverage(data) {
    const labels = {
      deepseek_notes: 'DeepSeek AI (historical answer)', coze_notes_agent: 'Coze AI',
      local_fallback: 'Local excerpts', local_clarification: 'Clarification rule'
    };
    const source = 'Answer source: ' + (labels[data.answering_source] || 'Unknown');
    const strategy = data.retrieval_strategy ? ' · Retrieval: ' + data.retrieval_strategy : '';
    const coverage = answer.querySelector('#notes-coverage');
    const partial = data.evidence_status === 'partial' || !!data.missing_information;
    const toggle = answer.querySelector('[aria-controls="notes-coverage"]');
    toggle.hidden = partial;
    coverage.hidden = !partial;
    coverage.classList.toggle('partial-coverage', partial);
    const header = makeNode('div', undefined, 'coverage-header');
    if (partial) header.append(makeNode('h3', 'Partial coverage'));
    header.append(makeNode('span', source + strategy, 'coverage-meta'));
    coverage.replaceChildren(header);
    if (data.evidence_message && data.sections?.length) {
      coverage.append(makeNode('p', data.evidence_message));
    }
    if (data.missing_information && data.missing_information !== data.evidence_message) {
      coverage.append(makeNode('p', data.missing_information, 'answer-gap'));
    }
  }

  function togglePanel(button, open) {
    button.setAttribute('aria-expanded', String(open));
    document.getElementById(button.getAttribute('aria-controls')).hidden = !open;
  }

  for (const button of toggles) {
    button.addEventListener('click', () => togglePanel(button, button.getAttribute('aria-expanded') !== 'true'));
  }

  function renderWebResult(result) {
    const links = makeNode('ul', undefined, 'web-sources');
    const seen = new Set();
    for (const source of result.sources || []) {
      let url;
      try { url = new URL(source.url); } catch { continue; }
      if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || seen.has(url.href)) continue;
      seen.add(url.href);
      const link = makeNode('a', source.title?.trim() || url.hostname);
      link.href = url.href;
      link.rel = 'noopener noreferrer';
      link.target = '_blank';
      const item = makeNode('li');
      item.append(link);
      links.append(item);
    }
    // An unsupported model response must never be presented as a sourced answer.
    if (!seen.size) {
      webContent.textContent = 'No usable web sources were found for this question.';
      return;
    }
    const text = result.web_answer?.trim();
    webTitle.textContent = text ? 'Web Search answer' : 'Web Search';
    webContent.replaceChildren(makeNode('p', text || 'No separate web answer was available.', 'web-answer'));
    const verdict = {
      supported: 'Agrees with the course answer', partial: 'Partial agreement',
      conflict: 'Conflicts with the course answer', insufficient: 'Not enough evidence to compare'
    }[result.verdict];
    if (verdict) {
      const comparison = makeNode('div', undefined, 'web-comparison');
      comparison.append(makeNode('strong', verdict));
      if (result.reason?.trim()) comparison.append(makeNode('p', result.reason.trim()));
      webContent.append(comparison);
    }
    webContent.append(makeNode('h3', 'Web sources'), links);
  }

  async function searchWeb(id) {
    const request = new AbortController();
    webRequest = request;
    webTitle.textContent = 'Web Search';
    webContent.textContent = 'Searching the web…';
    webContent.setAttribute('aria-busy', 'true');
    webResult.hidden = false;
    // The Web Search bot has a 90 second transport timeout.
    const timeout = setTimeout(() => request.abort(), 100000);
    try {
      const result = await api('/api/notes/' + encodeURIComponent(id) + '/web-check', {
        method: 'POST', signal: request.signal
      });
      if (webRequest === request) renderWebResult(result);
    } catch (error) {
      if (webRequest !== request) return;
      webContent.textContent = error.status === 503
        ? 'Web Search is not configured for this site.'
        : 'Web Search is temporarily unavailable. Your Notes response is still available above.';
    } finally {
      clearTimeout(timeout);
      if (webRequest === request) {
        webContent.setAttribute('aria-busy', 'false');
        webRequest = null;
      }
    }
  }

  feedback.addEventListener('submit', async event => {
    event.preventDefault();
    const button = feedback.querySelector('button');
    if (!recordId || button.disabled) return;
    const checkedRecord = recordId;
    button.disabled = true;
    try {
      await api('/api/notes/' + encodeURIComponent(checkedRecord) + '/feedback', {
        method: 'POST', body: JSON.stringify(jsonData(feedback))
      });
      if (recordId === checkedRecord) setFormMessage(feedback, 'Feedback sent. Your teacher can now review it.');
    } catch (error) {
      if (recordId !== checkedRecord) return;
      setFormMessage(feedback, error.message, true);
      button.disabled = false;
    }
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    const submit = form.querySelector('button[type="submit"]');
    if (submit.disabled) return;
    const payload = jsonData(form);
    const controls = Array.from(form.elements).filter(control => !control.disabled);
    controls.forEach(control => { control.disabled = true; });
    recordId = null;
    webRequest?.abort();
    webRequest = null;
    webResult.hidden = true;
    webContent.replaceChildren();
    answer.classList.add('hidden');
    setFormMessage(form, 'Preparing your explanation…');
    try {
      const data = await api('/api/notes/ask', {method: 'POST', body: JSON.stringify(payload)});
      recordId = data.record_id;
      if (data.lab_saved) form.dispatchEvent(new CustomEvent('lab-saved', {detail: recordId}));
      for (const button of toggles) togglePanel(button, false);
      feedback.reset();
      feedback.querySelector('button').disabled = false;
      setFormMessage(feedback, '');
      answer.querySelector('#notes-submitted-question').textContent = 'You asked “' + payload.question.trim() + '”';
      renderAnswer(data, payload);
      setFormMessage(form, '');
      answer.classList.remove('hidden');
      // The course answer and feedback remain usable while Web Search runs.
      if (recordId) void searchWeb(recordId);
      answer.focus({preventScroll: true});
      if (answer.getBoundingClientRect().bottom > window.innerHeight) {
        answer.scrollIntoView({block: 'start'});
      }
    } catch (error) {
      setFormMessage(form, error.message, true);
    } finally {
      controls.forEach(control => { control.disabled = false; });
    }
  });
})();
