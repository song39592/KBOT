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
      select.append(new Option("Choose a definition", ""));
      (quiz.right || []).forEach((definition, rightIndex) => select.append(new Option(definition, String(rightIndex))));
      const selected = makeNode("span", select.selectedOptions[0].text, "match-value");
      selected.setAttribute("aria-hidden", "true");
      select.addEventListener("change", () => { selected.textContent = select.selectedOptions[0].text; });
      selectWrap.append(select, selected);
      row.append(selectWrap);
      container.append(row);
    });
    form.append(container);
  } else {
    const label = makeNode("label", quiz.type === "short_answer" ? "Your answer" : "Complete the blank", "field-label");
    const control = quiz.type === "short_answer" ? document.createElement("textarea") : document.createElement("input");
    control.name = "answer";
    control.autocomplete = "off";
    if (control.tagName === "TEXTAREA") control.rows = 5;
    label.append(control);
    form.append(label);
  }
  const actions = makeNode("div", undefined, "answer-actions");
  const submit = makeNode("button", "Submit answer", "btn-primary");
  submit.type = "submit";
  const skip = makeNode("button", "Skip Question", "btn-secondary skip-question");
  skip.type = "button";
  skip.title = "Get another question of the same type without a score";
  actions.append(submit, skip);
  const hint = makeNode("p", "Skip for a new question of the same type without a score.", "skip-hint");
  hint.id = "skip-hint";
  skip.setAttribute("aria-describedby", hint.id);
  form.append(actions, hint);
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
        if (option.is_correct) item.append(makeNode("span", option.is_selected ? "Correct" : "Missed", "answer-option-tag"));
        if (option.is_selected) item.append(makeNode("span", option.is_correct ? "Your choice" : "Incorrect selection", "answer-option-tag"));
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

  const card = document.querySelector("#exercise-card");
  const setup = document.querySelector("#question-setup");
  const topicSummary = document.querySelector("#quiz-topic");
  const label = document.body.dataset.quizLabel || quizType;

  function message(text, isError = false) {
    status.textContent = text;
    status.className = !text ? "status-message hidden" : isError ? "error-msg" : "status-message";
    if (isError) status.focus();
  }

  function showOnMobile(element) {
    if (!window.matchMedia("(max-width: 760px)").matches) return;
    element.tabIndex = -1;
    element.focus({ preventScroll: true });
    card.scrollIntoView({ block: "start" });
  }

  async function postAndContinue(endpoint, payload, container, pending) {
    if (working) return;
    working = true;
    const controls = container.querySelectorAll("button:enabled, input:enabled, select:enabled, textarea:enabled");
    container.inert = true;
    controls.forEach(control => { control.disabled = true; });
    message(pending);
    try {
      const result = await api(endpoint, { method: "POST", body: JSON.stringify(payload) });
      window.location.assign(result.redirect);
    } catch (error) {
      working = false;
      container.inert = false;
      controls.forEach(control => { control.disabled = false; });
      message(error.message, true);
    }
  }

  function showSkipAction(error) {
    const actions = makeNode("div", undefined, "generation-recovery-actions");
    const retry = makeNode("button", "Retry generation", "btn-primary");
    retry.type = "button";
    retry.addEventListener("click", generateQuestion);
    const skip = makeNode("button", error.data.skip_label, "btn-secondary");
    skip.type = "button";
    skip.addEventListener("click", () => {
      postAndContinue("/api/exercise/skip", { quiz_type: quizType }, card, "Updating your quiz…");
    });
    actions.append(retry, skip);
    target.replaceChildren(actions);
    generate.classList.add("hidden");
    if (fixedTopic || topicInput?.disabled) setup.classList.add("hidden");
    message(error.message + " " + error.data.recovery_hint + " Retrying does not count as a skip.", true);
    showOnMobile(status);
  }

  function showFeedback(result, quizId) {
    const feedback = resultCard(result);
    target.append(feedback);
    renderCitations("#citations", result.citations);
    const actions = makeNode("div", undefined, "completion-actions");
    if (result.completed) {
      message("Quiz session complete.");
      const history = makeNode("a", "View My History", "btn-primary");
      history.href = result.redirect;
      const restart = makeNode("a", "Start New Session", "btn-secondary");
      restart.href = card.dataset.setupUrl;
      actions.append(history, restart);
    } else {
      const last = quizType === "short_answer";
      const next = result.is_correct ? "Continue to the next question type" : "Try another " + label + " question";
      const link = makeNode("a", next, "btn-primary feedback-continue");
      link.href = result.redirect;
      actions.append(link);
      if (last) {
        message("Your score is saved. Try another short answer or finish and view your history.");
        const finish = makeNode("button", "Finish and view history", "btn-secondary");
        finish.type = "button";
        finish.addEventListener("click", () => {
          postAndContinue("/api/exercise/finish", { quiz_id: quizId }, actions, "Finishing your quiz…");
        });
        actions.append(finish);
      } else {
        message(result.is_correct
          ? "Correct. Review the explanation, then continue when ready."
          : "Incorrect. Review the explanation, then try another " + label + " question.");
      }
    }
    target.append(actions);
    showOnMobile(status);
  }

  async function generateQuestion() {
    if (working || target.querySelector("#answer-form, .feedback-card")) return;
    const topic = topicValue();
    working = true;
    generate.disabled = true;
    if (topicInput) topicInput.disabled = true;
    target.replaceChildren();
    message("Finding a " + label + " question…");
    try {
      const data = await requestQuestion(topic);
      const quiz = data.quiz;
      setup.classList.add("hidden");
      topicSummary.querySelector("strong").textContent = data.topic || "All topics in this chapter";
      topicSummary.classList.remove("hidden");
      if (data.source_label) {
        const badge = makeNode("p", data.source_label, "quiz-source-label");
        if (data.generated_by_ai) badge.classList.add("quiz-source-ai");
        else if (data.from_question_bank) badge.classList.add("quiz-source-bank");
        target.append(badge);
      }
      const stem = makeNode("h2", quiz.question, "quiz-stem");
      const form = answerControl(quiz);
      target.append(stem, form);
      const notice = [data.fallback_notice, data.match_notice, data.diversity_notice].filter(Boolean).join(" ");
      message(notice);
      form.addEventListener("input", () => {
        if (status.classList.contains("error-msg")) message(notice);
      });
      showOnMobile(stem);

      const read = () => readStudentAnswer(form, quiz);
      const blank = answer => Array.isArray(answer)
        ? answer.every(item => item === null)
        : !String(answer ?? "").trim();

      form.querySelector(".skip-question").addEventListener("click", () => {
        if (!blank(read()) && !window.confirm("Skip this question? Your current answer will be discarded without a score.")) return;
        postAndContinue("/api/exercise/skip", { quiz_type: quizType, quiz_id: data.quiz_id }, form,
          "Getting another " + label + " question…");
      });

      form.addEventListener("submit", async event => {
        event.preventDefault();
        if (working) return;
        const answer = read();
        if (blank(answer)) {
          message("Answer the question or choose Skip Question to get another one without a score.", true);
          return;
        }
        if (quiz.type === "matching" && answer.some(item => item === null || Number.isNaN(item))) {
          message("Match every term before submitting.", true);
          return;
        }
        working = true;
        const controls = Array.from(form.elements);
        controls.forEach(control => { control.disabled = true; });
        message("Checking your answer…");
        try {
          const result = await api("/api/exercise/submit", {
            method: "POST",
            body: JSON.stringify({ quiz_id: data.quiz_id, answer }),
          });
          form.remove();
          showFeedback(result, data.quiz_id);
        } catch (error) {
          if (error.data?.can_skip) showSkipAction(error);
          else {
            controls.forEach(control => { control.disabled = false; });
            message(error.message, true);
          }
        } finally {
          working = false;
        }
      });
    } catch (error) {
      if (topicInput) topicInput.disabled = false;
      generate.disabled = false;
      if (error.data?.can_skip) showSkipAction(error);
      else {
        setup.classList.remove("hidden");
        generate.classList.remove("hidden");
        message(error.message, true);
      }
    } finally {
      working = false;
    }
  }

  generate.addEventListener("click", generateQuestion);
  topicInput?.addEventListener("input", () => {
    // Recovery actions apply only to the topic that actually failed.
    if (target.querySelector(".generation-recovery-actions")) {
      target.replaceChildren();
      generate.classList.remove("hidden");
      message("");
    }
  });
  topicInput?.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      generateQuestion();
    }
  });
  if (autoGenerate || fixedTopic) window.setTimeout(generateQuestion, 80);
}
