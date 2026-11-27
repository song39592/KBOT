# Multi-answer Question Verification Integration Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integrate the independent True/False and MCQ verification gate with the merged multi-answer MCQ contract without changing teammate-owned grading, storage, bank, history or UI behavior.

**Architecture:** The merged `common.mcq_answers.correct_indices()` helper remains the canonical private answer-set reader. The verification request exposes only the public single/multiple mode, the verifier evaluates every option independently, deterministic code derives the supported set, and the gate compares that set with the private generated key using exact set equality. Existing evidence capture, bounded Tavily recheck, audit persistence and exercise hook remain isolated.

**Tech Stack:** Python 3.12, Flask, pytest, jsonschema, existing Coze/Tavily adapters.

**Spec:** `docs/MULTI_ANSWER_MCQ_INTEGRATION_CHECKLIST.md`

## Global Constraints

- Base integration on merged GitHub `main` SHA `1cd1c5502846e02d87392be408290c7c6717180b`.
- Preserve teammate ownership of parsing, grading, student payload/UI, bank import/export, history and Kahoot behavior.
- Gate generated True/False and MCQ only; bank questions and other types remain unchanged.
- Never send the generated answer key, explanation, answer count or private audit fields to the verifier or student before submission.
- A pass requires an answerable deterministic summary and exact equality between the independently supported option set and the private generated key.
- Conditional web search remains one bounded search and one recheck only for ordinary insufficient evidence; uncertainty, conflict, invalid content and answer mismatch remain blocked.
- No GitHub push/PR/merge, Coze publication or Docker/MySQL deployment in this plan.

## Review Focus

- Legacy `correct_index: 0` remains valid after the merged parser changes.
- Single-answer MCQ behavior and True/False behavior remain unchanged.
- Multi-answer supported sets are order-insensitive but exact; missing or extra supported answers block.
- An undetermined option in multiple mode triggers ordinary insufficient evidence rather than a false pass.
- Student generation responses never expose `correct_index`, `correct_indices`, supported sets or audit content.

---

### Task 1: Establish the merged-main baseline and integrate upstream

**Files:**
- Modify by merge resolution: `HKU_CoLearning_KBot_Formal_v8.0.13/common/quiz_parser.py`
- Modify by merge resolution: `HKU_CoLearning_KBot_Formal_v8.0.13/common/quiz_engine.py`
- Modify by merge resolution: `HKU_CoLearning_KBot_Formal_v8.0.13/student_app/blueprints/exercise.py`
- Update: `PROJECT_CONTEXT.md`

**Interfaces:**
- Consumes: merged `correct_indices(quiz) -> list[int]`, `chapter_fallback`, `topic_match`, and teammate-owned objective flow.
- Produces: a branch containing both merged-main behavior and the existing independent verification hook, with the numeric-zero parser fix retained only if the upstream test still fails.

- [ ] Record dependency and full-suite results for the isolated `1cd1c55` snapshot and compare failed IDs with the previous Windows baseline.
- [ ] Merge `origin/main` into the feature branch; preserve upstream logic and resolve only the three shared files.
- [ ] Run the parser zero-index regression and merged MCQ objective tests.
- [ ] Commit the merge resolution without changing verification semantics.

### Task 2: Add exact answer-set verification semantics

**Files:**
- Modify: `HKU_CoLearning_KBot_Formal_v8.0.13/common/question_verification/aggregation.py`
- Modify: `HKU_CoLearning_KBot_Formal_v8.0.13/common/question_verification/protocol.py`
- Modify: `HKU_CoLearning_KBot_Formal_v8.0.13/common/question_verification/verification_prompt.txt`
- Modify: `HKU_CoLearning_KBot_Formal_v8.0.13/common/question_verification/verification_response.schema.json`
- Test: `HKU_CoLearning_KBot_Formal_v8.0.13/tests/test_verification_aggregation.py`
- Test: `HKU_CoLearning_KBot_Formal_v8.0.13/tests/test_question_verification.py`

**Interfaces:**
- Consumes: `correct_indices(quiz) -> list[int]` and validated per-option verdicts.
- Produces: `summarize_mcq(entries, *, multiple_answers=False)` and a request `answer_mode` of `single` or `multiple`; deterministic response `answer` is a string for single mode or a sorted option-ID list for multiple mode.

- [ ] Write failing unit tests for 2–5 options, no key leakage, multi exact-set pass, key mismatch, missing/extra/undetermined results, and digest separation.
- [ ] Run the focused tests and confirm they fail for missing multi-answer support.
- [ ] Implement the smallest aggregation, request validation, schema and prompt changes using the merged helper.
- [ ] Re-run the focused tests and the complete verification unit suite.
- [ ] Commit the protocol adaptation.

### Task 3: Preserve exercise gating, privacy, cache and submission behavior

**Files:**
- Modify only if required: `HKU_CoLearning_KBot_Formal_v8.0.13/student_app/blueprints/exercise.py`
- Test: `HKU_CoLearning_KBot_Formal_v8.0.13/tests/test_verification_http.py`
- Test: `HKU_CoLearning_KBot_Formal_v8.0.13/tests/test_verification_generation.py`

**Interfaces:**
- Consumes: Task 2 exact-set `VerificationResult` and merged student `multiple_answers`/array-submission contract.
- Produces: generated multi-answer questions are displayed only after exact-set verification; private keys/audits remain server-side; submission order follows teammate canonicalization.

- [ ] Write failing HTTP tests for verified multi-answer display, mismatch/uncertainty blocking, public privacy, cached reuse, and order-insensitive correct submission.
- [ ] Run the focused HTTP tests and confirm the new multi-answer cases fail for the intended reason.
- [ ] Make only the minimum exercise-boundary change required by the merged draft contract.
- [ ] Re-run HTTP verification tests plus teammate multi-answer tests.
- [ ] Commit the integration tests and minimal hook change.

### Task 4: Full regression, documentation and handoff

**Files:**
- Update: `HKU_CoLearning_KBot_Formal_v8.0.13/QUESTION_VERIFICATION.md`
- Update: `HKU_CoLearning_KBot_Formal_v8.0.13/VERIFICATION_TEST_RESULTS.md`
- Update: `docs/MULTI_ANSWER_MCQ_INTEGRATION_CHECKLIST.md`
- Update: `PROJECT_CONTEXT.md`

**Interfaces:**
- Consumes: Tasks 1–3 and the merged-main baseline JUnit report.
- Produces: a reviewable local integration branch and evidence-backed handoff; remote publication/deployment remains a separate authorized step.

- [ ] Run `python -m pip check`.
- [ ] Run all verification-specific tests and record exact counts.
- [ ] Run `python -m pytest -q tests validation_tests --junitxml=<integration-results>` outside the loopback-restricted sandbox and compare failed IDs with the merged-main baseline.
- [ ] Inspect the diff against `origin/main`, confirm only intended verification files plus necessary shared resolutions changed, and run `git diff --check`.
- [ ] Update current project context and test-result documents with verified facts only.
- [ ] Perform final code review and one TDD fix pass for any Important/Critical findings; do not push or deploy.
