function jsonData(form) {
  return Object.fromEntries(new FormData(form).entries());
}

class ApiError extends Error {
  constructor(message, data = {}, status = 0) {
    super(message);
    this.name = "ApiError";
    this.data = data || {};
    this.status = status;
  }
}

async function api(url, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body !== undefined && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
  const response = await fetch(url, { ...options, headers });
  let data;
  try { data = await response.json(); }
  catch (_error) { data = { ok: false, error: "The server returned an unreadable response." }; }
  if (!response.ok || !data.ok) throw new ApiError(data.error || "The request could not be completed.", data, response.status);
  return data;
}

function setFormMessage(form, text, isError = false) {
  const message = form.querySelector(".message");
  if (!message) return;
  message.textContent = text || "";
  message.classList.toggle("error-msg", Boolean(text) && isError);
  message.classList.toggle("status-message", Boolean(text) && !isError);
  message.classList.toggle("hidden", !text);
}

function bindJsonForm(selector, url) {
  const form = document.querySelector(selector);
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    setFormMessage(form, "Working…");
    const submit = form.querySelector('button[type="submit"], button:not([type])');
    if (submit) submit.disabled = true;
    try {
      const data = await api(url, { method: "POST", body: JSON.stringify(jsonData(form)) });
      if (data.redirect) window.location.assign(data.redirect);
      else setFormMessage(form, "Saved.");
    } catch (error) {
      setFormMessage(form, error.message, true);
    } finally {
      if (submit) submit.disabled = false;
    }
  });
}

const logoutButton = document.querySelector("#logoutBtn");
if (logoutButton) {
  logoutButton.addEventListener("click", async () => {
    try {
      const data = await api("/logout", { method: "POST", body: "{}" });
      window.location.assign(data.redirect || "/login");
    } catch (_error) {
      window.location.assign("/login");
    }
  });
}

function makeNode(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function renderCitations(targetSelector, citations) {
  const target = document.querySelector(targetSelector);
  if (!target) return;
  target.replaceChildren();
  if (!Array.isArray(citations) || citations.length === 0) return;
  target.append(makeNode("h3", "Course-note references", "reference-heading"));
  citations.forEach((reference) => {
    const card = makeNode("article", undefined, "citation-card");
    const source = reference.source_file || "Course material";
    const section = reference.section || reference.chapter || "Section";
    const page = reference.page === undefined || reference.page === null ? "n/a" : reference.page;
    card.append(makeNode("strong", `${reference.reference_id ? "["+reference.reference_id+"] " : ""}${source} · ${section} · page ${page}`));
    card.append(makeNode("p", reference.excerpt || ""));
    target.append(card);
  });
}

function answerControl(quiz) {
  const form = makeNode("form", undefined, "answer-form");
  form.id = "answer-form";
  if (quiz.type === "true_false" || quiz.type === "mcq") {
    const multiple = quiz.type === "mcq" && quiz.multiple_answers;
    form.append(makeNode("p", multiple ? "Select all correct answers. Full credit requires all correct choices and no extra choices." : "Choose one answer.", "answer-instructions"));
    const grid = makeNode("div", undefined, "choice-grid");
    (quiz.options || []).forEach((option, index) => {
      const label = makeNode("label", undefined, "choice-btn");
      const input = document.createElement("input");
      input.type = multiple ? "checkbox" : "radio";
      input.name = "answer";
      input.value = String(index);
      input.required = !multiple;
      const marker = makeNode("span", String.fromCharCode(65 + index), "choice-marker");
      const text = makeNode("span", option, "choice-text");
      label.append(input, marker, text);
      grid.append(label);
    });
    form.append(grid);
  } else if (quiz.type === "matching") {
    const container = makeNode("div", undefined, "matching-form");
    (quiz.left || []).forEach((term, index) => {
      const row = makeNode("label", undefined, "matching-row");
      row.append(makeNode("strong", term, "matching-term"));
      const selectWrap = makeNode("span", undefined, "custom-select");
      const select = document.createElement("select");
      select.name = `match_${index}`;
      select.required = true;
      select.append(new Option("Choose a definition", ""));
      (quiz.right || []).forEach((definition, rightIndex) => select.append(new Option(definition, String(rightIndex))));
      selectWrap.append(select);
      row.append(selectWrap);
      container.append(row);
    });
    form.append(container);
  } else {
    const label = makeNode("label", quiz.type === "short_answer" ? "Your answer" : "Complete the blank", "field-label");
    const control = quiz.type === "short_answer" ? document.createElement("textarea") : document.createElement("input");
    control.name = "answer";
    control.required = true;
    control.autocomplete = "off";
    if (control.tagName === "TEXTAREA") control.rows = 5;
    label.append(control);
    form.append(label);
  }
  const submit = makeNode("button", "Submit answer", "btn-primary");
  submit.type = "submit";
  form.append(submit);
  return form;
}

function readStudentAnswer(form, quiz) {
  const values = new FormData(form);
  if (quiz.type === "mcq" && quiz.multiple_answers) return values.getAll("answer").map(Number);
  if (quiz.type === "matching") {
    return (quiz.left || []).map((_term, index) => {
      const value = values.get(`match_${index}`);
      return value === null || value === "" ? null : Number(value);
    });
  }
  return values.get("answer");
}

function formatReferenceAnswer(value) {
  if (Array.isArray(value)) return value.join("; ");
  if (value && typeof value === "object") return Object.entries(value).map(([key, item]) => `${key} → ${item}`).join("; ");
  return String(value ?? "");
}

function appendReviewRow(target, label, value, className = "") {
  if (value === undefined || value === null || String(value).trim() === "") return;
  const row = makeNode("p", undefined, className);
  row.append(makeNode("strong", `${label}: `), document.createTextNode(String(value)));
  target.append(row);
}

function resultCard(result) {
  const card = makeNode("section", undefined, `feedback-card ${result.is_correct ? "feedback-good" : "feedback-bad"}`);
  card.append(makeNode("h3", `${result.score}/100 · ${result.is_correct ? "Correct" : "Incorrect"}`));

  const review = result.review;
  if (review && typeof review === "object") {
    const reviewBlock = makeNode("div", undefined, "answer-review");
    reviewBlock.append(makeNode("h4", "Answer review"));
    appendReviewRow(reviewBlock, "Question type", review.question_type);
    appendReviewRow(reviewBlock, "Question", review.question, "answer-review-question");
    appendReviewRow(reviewBlock, "Your answer", review.student_answer);
    appendReviewRow(reviewBlock, "Result", review.result);
    appendReviewRow(reviewBlock, "Score", `${review.score}/100`);

    if (Array.isArray(review.options) && review.options.length) {
      const optionsTitle = makeNode("p", undefined, "answer-review-options-title");
      optionsTitle.append(makeNode("strong", "Options:"));
      reviewBlock.append(optionsTitle);
      const options = makeNode("ol", undefined, "answer-review-options");
      review.options.forEach((option) => {
        const item = makeNode("li", undefined, `${option.is_correct ? "answer-option-correct " : ""}${option.is_selected ? "answer-option-selected" : ""}`.trim());
        item.append(makeNode("span", `${option.label}. `, "answer-option-label"), document.createTextNode(option.text || ""));
        if (option.is_correct) item.append(makeNode("span", "Correct", "answer-option-tag"));
        if (option.is_selected) item.append(makeNode("span", "Your choice", "answer-option-tag"));
        options.append(item);
      });
      reviewBlock.append(options);
    }
    appendReviewRow(reviewBlock, review.correct_label || "Correct answer", review.correct_answer, "answer-review-correct");
    card.append(reviewBlock);
  }

  if (Array.isArray(result.key_point_results) && result.key_point_results.length) {
    const assessment = makeNode("div", undefined, "key-point-assessment");
    assessment.append(makeNode("h4", "Key-point assessment"));
    const list = makeNode("ol", undefined, "key-point-list");
    result.key_point_results.forEach((item) => {
      const row = makeNode("li");
      const credit = Number.isFinite(Number(item.credit)) ? Number(item.credit) : 0;
      row.append(
        makeNode("strong", `${credit}/100: `),
        document.createTextNode(item.comment || "No assessment comment was returned.")
      );
      list.append(row);
    });
    assessment.append(list);
    card.append(assessment);
  }

  if (result.feedback) {
    const row = makeNode("p", undefined, "feedback-detail");
    row.append(makeNode("strong", "Feedback: "), document.createTextNode(result.feedback));
    card.append(row);
  }
  const reviewAlreadyShowsAnswer = review && review.correct_answer;
  if (!reviewAlreadyShowsAnswer && result.correct_answer !== undefined && result.correct_answer !== null) {
    const row = makeNode("p", undefined, "reference-answer");
    row.append(makeNode("strong", "Reference answer: "), document.createTextNode(formatReferenceAnswer(result.correct_answer)));
    card.append(row);
  }
  if (result.explanation && !(result.feedback || "").includes(result.explanation)) {
    const row = makeNode("p", undefined, "feedback-explanation");
    row.append(makeNode("strong", "Explanation: "), document.createTextNode(result.explanation));
    card.append(row);
  }
  return card;
}

function setupExercise(quizType, autoGenerate = false, fixedTopic = "") {
  const generate = document.querySelector("#generate");
  const target = document.querySelector("#quiz");
  const status = document.querySelector("#status");
  const topicInput = document.querySelector("#topic");
  const citations = document.querySelector("#citations");
  if (!generate || !target || !status || !citations) return;

  let working = false;
  const topicValue = () => (fixedTopic || topicInput?.value || "").trim();
  const sleep = (milliseconds) => new Promise((resolve) => window.setTimeout(resolve, milliseconds));

  async function requestQuestion(topic) {
    // Multiple tabs or a duplicate auto-generate can reach the same server-side
    // session. The backend returns 202/pending while the original request owns
    // generation; poll for the saved result instead of starting another Agent call.
    for (let attempt = 0; attempt < 150; attempt += 1) {
      const data = await api("/api/exercise/generate", {
        method: "POST",
        body: JSON.stringify({ quiz_type: quizType, topic }),
      });
      if (!data.pending) return data;
      status.textContent = data.message || "The same question is still being generated…";
      status.className = "status-message";
      await sleep(Number(data.retry_after_ms) || 700);
    }
    throw new ApiError("Question generation did not finish within the safe wait period.", { can_skip: false }, 504);
  }

  function showSkipAction(error) {
    if (!error?.data?.can_skip) return;
    const actions = makeNode("div", undefined, "generation-recovery-actions");
    const retry = makeNode("button", "Retry generation", "btn-secondary");
    retry.type = "button";
    retry.addEventListener("click", generateQuestion);
    const skip = makeNode("button", `Skip unavailable ${document.body.dataset.quizLabel || quizType}`, "btn-secondary");
    skip.type = "button";
    skip.addEventListener("click", async () => {
      retry.disabled = true;
      skip.disabled = true;
      status.textContent = "Recording the unavailable stage and continuing…";
      status.className = "status-message";
      try {
        const result = await api("/api/exercise/skip", {
          method: "POST",
          body: JSON.stringify({ quiz_type: quizType }),
        });
        window.location.assign(result.redirect);
      } catch (skipError) {
        status.textContent = skipError.message;
        status.className = "error-msg";
        retry.disabled = false;
        skip.disabled = false;
      }
    });
    actions.append(retry, skip);
    target.replaceChildren(actions);
  }

  async function generateQuestion() {
    if (working) return;
    // Topic may be empty: backend prefers the teacher question bank, then AI.
    const topic = topicValue();
    working = true;
    generate.disabled = true;
    status.textContent = topic
      ? "Checking the teacher question bank, then generating if needed…"
      : "Checking the teacher question bank (no topic), else AI will generate…";
    status.className = "status-message";
    target.replaceChildren();
    citations.replaceChildren();
    try {
      const data = await requestQuestion(topic);
      if (topicInput) topicInput.disabled = true;
      const quiz = data.quiz;
      if (data.source_label) {
        const badge = makeNode("p", data.source_label, "quiz-source-label");
        if (data.generated_by_ai) badge.classList.add("quiz-source-ai");
        else if (data.from_question_bank) badge.classList.add("quiz-source-bank");
        target.append(badge);
      }
      target.append(makeNode("h2", quiz.question, "quiz-stem"));
      const form = answerControl(quiz);
      target.append(form);
      // References and answer keys remain hidden until after submission.
      const notice = [data.fallback_notice, data.match_notice, data.diversity_notice].filter(Boolean).join(" ");
      status.textContent = notice;
      status.className = notice ? "status-message" : "status-message hidden";

      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (working) return;
        const submit = form.querySelector('button[type="submit"]');
        const answer = readStudentAnswer(form, quiz);
        if (quiz.type === "mcq" && quiz.multiple_answers && answer.length === 0) {
          status.textContent = "Select at least one answer before submitting.";
          status.className = "error-msg";
          return;
        }
        if (quiz.type === "matching" && answer.some((item) => item === null || Number.isNaN(item))) {
          status.textContent = "Match every term before submitting.";
          status.className = "error-msg";
          return;
        }
        working = true;
        if (submit) submit.disabled = true;
        try {
          const result = await api("/api/exercise/submit", {
            method: "POST",
            body: JSON.stringify({ quiz_id: data.quiz_id, answer }),
          });
          form.remove();
          target.append(resultCard(result));
          renderCitations("#citations", result.citations);
          if (result.completed) {
            status.textContent = "Quiz flow complete. You have finished all five question types.";
            status.className = "status-message";
            const actions = makeNode("div", undefined, "completion-actions");
            const history = makeNode("a", "View My History", "btn-primary");
            history.href = "/history";
            const restart = makeNode("a", "Start New Session", "btn-secondary");
            restart.href = "/exercise/setup";
            actions.append(history, restart);
            target.append(actions);
            generate.classList.add("hidden");
            return;
          }
          const nextLabel = document.body.dataset.nextLabel || "next step";
          if (result.is_correct) {
            status.textContent = "Correct. Review the explanation, then continue when ready.";
          } else {
            status.textContent = `Incorrect. Review the explanation, then try another ${document.body.dataset.quizLabel || quizType} question when ready.`;
          }
          status.className = "status-message";
          const continueLabel = result.is_correct ? "Continue to the next question type" : `Try another ${document.body.dataset.quizLabel || quizType} question`;
          const continueLink = makeNode("a", continueLabel, "btn-secondary feedback-continue");
          continueLink.href = result.redirect;
          target.append(continueLink);
          // Keep the reference answer and source page visible before following
          // the enforced sequence. The student may continue immediately.
          // Keep feedback visible until the learner explicitly continues.
        } catch (error) {
          status.textContent = error.data?.recovery_hint ? `${error.message} ${error.data.recovery_hint}` : error.message;
          status.className = "error-msg";
          if (error.data?.can_skip) showSkipAction(error);
          else if (submit) submit.disabled = false;
        } finally {
          working = false;
        }
      });
    } catch (error) {
      status.textContent = error.data?.recovery_hint ? `${error.message} ${error.data.recovery_hint}` : error.message;
      status.className = "error-msg";
      showSkipAction(error);
      if (topicInput && !fixedTopic && !error.data?.can_skip) topicInput.disabled = false;
    } finally {
      working = false;
      generate.disabled = false;
    }
  }

  generate.addEventListener("click", generateQuestion);
  topicInput?.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      generateQuestion();
    }
  });
  if (autoGenerate || fixedTopic) window.setTimeout(generateQuestion, 80);
}

function setupNotes() {
  const form = document.querySelector("#notes-form");
  const answer = document.querySelector("#notes-answer");
  if (!form || !answer) return;
  let recordId = null, busy = false;
  const expandButton = document.createElement('button');
  expandButton.type = 'button'; expandButton.className = 'btn-primary';
  expandButton.textContent = 'Search the web and check this answer';
  const webCheck = document.createElement('div');
  webCheck.setAttribute('aria-live', 'polite');
  answer.querySelector('.answer-text').after(expandButton, webCheck);
  expandButton.addEventListener('click', async () => {
    if (!recordId || busy) return;
    const checkedRecord = recordId;
    expandButton.disabled = true;
    webCheck.textContent = 'Searching the web and checking the answer…';
    try {
      const result = await api(`/api/notes/${encodeURIComponent(checkedRecord)}/web-check`, {method: 'POST'});
      if (recordId !== checkedRecord) return;
      const verdict = {supported: 'Supported', partial: 'Partially supported', conflict: 'Conflicting evidence', insufficient: 'Insufficient evidence'};
      webCheck.replaceChildren(makeNode('p', result.web_answer), makeNode('strong', verdict[result.verdict]), makeNode('p', result.reason));
      for (const source of result.sources) {
        const link = makeNode('a', source.title);
        link.href = source.url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        const row = makeNode('p');
        row.append(link);
        webCheck.append(row);
      }
    } catch (error) {
      if (recordId === checkedRecord) webCheck.textContent = error.message;
    } finally {
      if (recordId === checkedRecord) expandButton.disabled = false;
    }
  });
  const feedback = document.querySelector('#notes-feedback');
  feedback.addEventListener('submit', async event => {
    event.preventDefault();
    if (!recordId) return;
    const button = feedback.querySelector('button'); button.disabled = true;
    try {
      await api(`/api/notes/${recordId}/feedback`, {method:'POST', body:JSON.stringify(jsonData(feedback))});
      setFormMessage(feedback, 'Feedback sent. Your teacher can now review it.');
    } catch(error) { setFormMessage(feedback, error.message, true); button.disabled = false; }
  });
  form.addEventListener("submit", event => {
    event.preventDefault();
    if(!busy) ask(jsonData(form));
  });
  async function ask(payload) {
    if(busy) return;
    busy = true; expandButton.disabled = true;
    recordId = null;
    webCheck.replaceChildren();
    answer.classList.add('hidden');
    setFormMessage(form, "Preparing your explanation…");
    const submit = form.querySelector('button[type="submit"]');
    if (submit) submit.disabled = true;
    try {
      const data = await api("/api/notes/ask", { method: "POST", body: JSON.stringify(payload) });
      answer.classList.remove("hidden");
      const text = answer.querySelector(".answer-text");
      recordId = data.record_id;
      if (data.lab_saved) form.dispatchEvent(new CustomEvent('lab-saved', {detail: recordId}));
      feedback.reset(); feedback.querySelector('button').disabled = false; setFormMessage(feedback, '');
      text.replaceChildren();
      const sourceLabel = document.createElement('p');
      sourceLabel.textContent = 'Answer source: ' + ({deepseek_notes:'DeepSeek AI (historical answer)',coze_notes_agent:'Coze AI',local_fallback:'Local excerpts (AI unavailable or invalid response)',local_clarification:'Clarification rule'}[data.answering_source] || 'Unknown');
      if (data.retrieval_strategy) sourceLabel.textContent += ' · Retrieval: ' + data.retrieval_strategy;
      sourceLabel.style.fontSize = "0.85em";
      const notice = document.createElement('p'); notice.textContent = data.evidence_message || data.answer;
      if(data.missing_information) { const missing = document.createElement('p'); missing.textContent = 'Missing / unverified: ' + data.missing_information; notice.append(missing); }
      (data.sections || []).forEach(section => {
        const heading = document.createElement('strong');
        heading.textContent = section.kind === 'course' ? 'Course notes' : 'AI general knowledge — outside course materials';
        const paragraph = document.createElement('p'); paragraph.textContent = section.text;
        let container = text;
        container.append(paragraph);
        heading.style.fontSize="0.8em"; heading.style.fontWeight="normal"; container.append(heading);
        if(section.reference_ids.length) {
          const refs = document.createElement('p'); refs.textContent = 'References: ' + section.reference_ids.map(id => '['+id+']').join(', '); text.append(refs);
        }
      });
      const evidence = document.createElement('details');
      const summary = document.createElement('summary'); summary.textContent = 'Course coverage';
      evidence.append(summary, sourceLabel, notice);
      text.append(evidence);
      if(data.evidence_status === 'clarify') text.prepend(notice);
      renderCitations("#notes-citations", data.citations);
      document.querySelectorAll('#notes-citations .citation-card').forEach((card, i) => {
        const link = document.createElement('a');
        link.textContent = 'Open source & highlight (new tab)';
        link.href = (window.location.pathname.replace(/\/notes\/?$/, '')) + '/notes/' + encodeURIComponent(data.record_id) + '/reference/' + data.citations[i].reference_id;
        link.target = '_blank';
        link.rel = 'noopener';
        card.append(link);
      });
      setFormMessage(form, "");
    } catch (error) {
      setFormMessage(form, error.message, true);
    } finally {
      if (submit) submit.disabled = false;
      busy = false; expandButton.disabled = false;
    }
  }
}
