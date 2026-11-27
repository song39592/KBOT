# PROJECT_CONTEXT

## 1. Project goal and acceptance

Integrate the independent generated-question verification gate with the merged KBOT system for True/False and both single- and multiple-answer MCQ. A generated question is shown only when independently verified evidence yields an answerable result that exactly matches the private generated answer key/set. Local acceptance requires no new failed test IDs relative to merged `main`, no pre-submit answer leakage, and no regression in teammate multi-answer grading or progression.

## 2. Scope and explicit non-goals

- In scope: generated TF/MCQ evidence capture, independent verification, deterministic option aggregation, optional bounded web recheck, private audit/cache binding, minimal exercise integration and local tests.
- Teacher-bank questions bypass this gate; Matching, Fill Blank and Short Answer are unchanged.
- No automatic key correction, teacher review UI/notification, provider prompt publication, GitHub push/PR/remote merge, Docker/MySQL deployment or production change.
- Deployment remains deferred until the team lead schedules all-feature deployment.

## 3. Version and architecture

- Worktree: `C:/Users/41839/.codex/worktrees/32b8/KBOT`; branch `codex/question-verification-current`.
- Merged base: `origin/main` `1cd1c5502846e02d87392be408290c7c6717180b`, containing PR #8 head `c4c16e2` and cumulative PR #4/#5/#6 resolutions.
- App: `HKU_CoLearning_KBot_Formal_v8.0.13`.
- `common/question_verification/` owns protocol, schema/prompt, option aggregation, evidence, transport, settings, audit model and gate.
- Merged `common/mcq_answers.correct_indices()` is authoritative for private single/multiple keys. Teammate parsing, grading, UI, bank, history and export modules remain authoritative.
- Student exercise integration stores exact generation evidence and private verification ID. Bank and non-TF/MCQ routes remain unchanged.

## 4. Confirmed decisions

- The verifier receives question/options/evidence and public `answer_mode=single|multiple`, never the generated key, explanation or required answer count.
- Deterministic code derives supported IDs from validated per-option verdicts. Single mode requires exactly one supported and all others contradicted. Multiple mode requires at least two supported and every remaining option contradicted.
- Pass requires exact equality between derived IDs and private `correct_indices`; order is canonicalized. Missing, extra, contradicted or undetermined expected options remain blocked.
- Ordinary insufficient MCQ evidence may trigger at most one Tavily search (three bounded HTTPS snippets) and one verifier recheck when enabled. A complete exact result passes directly per Dr. Wu's 2026-11-26 confirmation. Conflict, malformed content, ambiguity, mismatch and unresolved evidence remain blocked.
- Defaults remain off. Technical/provider/search failure fails closed. Raw provider content and effective deterministic result remain separately auditable.
- The one merge conflict retained all independent fields: teammate `chapter_fallback` and verification `evidence_package`/`verification_record_id`.

## 5. Current progress and verified results

- Local merge commit: `5d31cd7`; protocol adaptation: `f2bf981`; multi-answer HTTP/web regression: `c2be901`. None has been pushed.
- Isolated merged-main baseline: `pip check` clean; `tests` 221 passed, 6 failed, 30 subtests; `validation_tests` 54 passed.
- TDD RED: seven new multi-answer protocol tests failed on the old single-answer behavior. GREEN: focused 65 passed. Final self-review also reproduced and fixed an option-order false mismatch; verification-specific final 102 passed.
- HTTP plus teammate MCQ target: 123 passed. Verified exact-set display, mismatch/uncertainty block, key privacy, cache reuse, `[2,0]` submission, 100 score and advancement.
- Final local regression: `tests` 323 passed, 6 failed, 30 subtests; `validation_tests` 54 passed. Combined 377 passed. Failed-ID comparison with merged-main baseline: `DELTA=0`.
- The six failures are inherited baseline issues outside this feature: one Windows SQLite cleanup, two teacher template/login assertions, one legacy HTTP logout assertion and two Short Answer citation-count assertions.
- No Coze/Tavily calls were made for this integration. Earlier authorized provider diagnostics remain documented in `VERIFICATION_TEST_RESULTS.md`.

## 6. Remaining work and next step

1. Complete final diff/code review and documentation commit locally.
2. User reviews the local test evidence and decides whether to authorize any external provider acceptance run.
3. Only after explicit authorization: prepare/push a review branch or PR. Do not merge GitHub from this worktree.
4. Coordinate any published Coze prompt update and later Docker/MySQL deployment with the owners/team lead.

## 7. Important files and evidence

- Design/merge matrix: `docs/MULTI_ANSWER_MCQ_INTEGRATION_CHECKLIST.md`.
- Execution plan: `docs/superpowers/plans/2026-11-27-multi-answer-verification-integration.md`.
- Configuration/behavior: `HKU_CoLearning_KBot_Formal_v8.0.13/QUESTION_VERIFICATION.md`.
- Results/limits: `HKU_CoLearning_KBot_Formal_v8.0.13/VERIFICATION_TEST_RESULTS.md`.
- Local JUnit: app `.venv/integration-tests-final.xml` and `.venv/integration-validation-final.xml` (ignored, not for commit).
- Secrets remain only in ignored local environment configuration; never record credential values here.
