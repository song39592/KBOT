# Multi-answer MCQ integration checklist

## Completed local integration — 2026-11-27

- Actual merged base: GitHub `main` `1cd1c5502846e02d87392be408290c7c6717180b`; it contains PR #8 head `c4c16e2` plus the cumulative PR #4/#5/#6 resolutions.
- Isolated merged-main baseline: dependency check clean; `tests` 221 passed, 6 failed, 30 subtests; `validation_tests` 54 passed. The six IDs match the saved Windows baseline.
- Local integration kept teammate parsing/grading/UI/storage as authoritative and changed only the independent verification protocol/schema/prompt/aggregation plus verification tests. The exercise merge conflict retained `chapter_fallback`, `evidence_package` and `verification_record_id`; no later business-route change was required.
- Verification request uses public `answer_mode=single|multiple` and never includes the key, explanation or required answer count. Exact set comparison remains backend-only through merged `correct_indices()`.
- Multi-answer HTTP acceptance covers exact-set display, mismatch/uncertainty blocking, no key leakage, cache reuse, unordered `[2,0]` submission, score 100 and advancement. Conditional web recheck covers complete-set pass and unresolved-set block with offline substitutes.
- Final local results: verification-specific 102 passed; combined verification/teammate MCQ target 123 passed; full `tests` 323 passed, 6 baseline failures, 30 subtests; `validation_tests` 54 passed. The final self-review added an option-order canonicalization regression and fixed the reproduced false mismatch. Failed-ID delta from merged main is zero.
- No GitHub push/PR/remote merge, provider call, Coze publication or Docker/MySQL deployment was performed. Remote integration remains blocked pending user review of local results.

## PR #8 preview — 2026-11-27

- GitHub `main` is `d040755`. PR #8 head is `c4c16e2` and its GitHub preview merge is `0258f92`. Use the eventual merged SHA as the integration base.
- The normalized MCQ accepts 2–5 options and uses the shared `common/mcq_answers.py` helper to read sorted distinct zero-based `correct_indices`. Older questions can use `correct_index`. The student draft exposes `multiple_answers` as a boolean and keeps the key private. Multi-answer submission accepts an array and grades by exact set equality. In the isolated preview, `[2,0]` for key `[0,2]` scored 100, while an omitted or extra selection scored 0.
- Numeric legacy `correct_index: 0` still fails parsing in the preview. String `"0"` and `correct_indices: [0,2]` parse successfully. Retain the narrow parser fix from `49c4f34` and its tests when replaying it.
- Both branches touch `common/quiz_engine.py`, `common/quiz_parser.py` and `student_app/blueprints/exercise.py`. Keep the PR's 2–5-option generation and grading, chapter fallback and bank routing. Replay the evidence snapshot, numeric-zero fix and verification at the display/cache/submit boundaries.
- A read-only three-way preview identified a conflict at draft construction. Preserve the PR's `chapter_fallback` alongside our `evidence_package` and `verification_record_id`.
- Local PR-only baseline on Windows with isolated configuration and model weights skipped. Dependency check passed, 77 targeted tests passed, and the combined suite reported 275 passed, 30 subtests passed and six failures. The failed test IDs match the saved Windows `d040755` baseline. The repo and virtual environment used for this run were local.
- The verification request should carry a question mode without disclosing any correct option or answer count beyond the public mode. Preserve the existing TF and single-answer rules. In multiple-answer mode, validated option verdicts must establish a complete set of at least two supported options, with each remaining option contradicted. An undetermined option keeps the set incomplete. Compare the independent set to the generated key only on the server. Use the merged shared helper for key normalization and maintain conditional web review for ordinary evidence insufficiency.

## Pre-merge verified state — 2026-11-27

- The initial pre-PR baseline was GitHub `main` at `d040755`.
- The local verification branch is based on that main revision and supports True/False plus the current single-answer MCQ contract.
- Current MCQ uses four options and one integer `correct_index`. Do not invent a replacement field or compatibility conversion before the teammate's merged contract is available.
- No GitHub, Coze or production configuration change is part of this checklist.

## Evidence available before the merge

- Fresh offline run on `220854f`: verification-specific suite 89 passed. Combined `tests validation_tests` yielded 283 passed, 30 subtests passed and the same six test IDs as the saved `d040755` baseline. One baseline failure is the older student flow scoring test. Compare failed IDs again after the merge, even if the totals match.
- `pip check` passed. A student app smoke test with in-memory SQLite, verification disabled and a stub knowledge dependency returned HTTP 200 for login, health and build info, and confirmed the audit table exists.
- The working-tree comparison against `d040755` found zero changes in the 18 recorded team-protected files. The full diff passes Git's whitespace check with `core.whitespace=cr-at-eol`. The plain check flags the two existing CRLF hook lines in `student_app/app.py`.
- The current verification suite includes HTTP tests for pass, content block, malformed response, cached question reuse, private fields and advancement. It also covers the zero-index parser regression, conditional web recheck and private audit persistence.
- Prior live tests established both real-provider TF scoring and the separate single-answer MCQ generation/verification pass. The latest sequential live student run reached MCQ and withheld it after verification. A separate MCQ run also withheld the question when two distractors remained undetermined after web review.
- `pending_review` persists a private audit and withholds the question. A teacher-facing approval interface is outside the current verification change.
- Multi-answer behavior, merged-version baseline and deployment acceptance depend on the incoming code. Record those as separate results.

## Ownership boundary

Treat the teammate's merged implementation as authoritative for the following concerns:

- generated-question parsing and canonical MCQ fields (`common/quiz_parser.py`);
- local objective grading (`common/grading_engine.py`);
- student answer payload, submission and private history (`student_app`);
- question-bank import/export and saved answer representation;
- feedback/history/Kahoot rendering and export;
- browser control type (radio buttons versus checkboxes) and validation.

Our adaptation should normally remain inside:

- `common/question_verification/protocol.py`;
- `common/question_verification/aggregation.py`;
- `common/question_verification/verification_prompt.txt`;
- `common/question_verification/verification_response.schema.json`;
- verification-specific tests and documentation;
- the smallest existing exercise verification boundary only if the merged contract requires it.

Do not replace or reformat teammate-owned files. If their merged contract is incomplete, report the exact missing boundary before changing it.

## Facts to re-check after the merge

1. Canonical field name and type for one or more correct answers.
2. Whether single-answer MCQ remains valid under the same type or becomes a separate type.
3. Whether submitted answers are indexes, letters, option IDs or option text, and whether order matters.
4. Whether the generator may choose the number of correct answers or receives a required count.
5. How teacher-bank questions, history records and exports persist multiple answers.
6. Whether the public student response still excludes every private answer field.
7. Whether old saved single-answer rows require backward-compatible reading or a migration.

## Verification behavior to preserve

- The verifier receives the question, option IDs/text and evidence, but never the generated answer key.
- Every option receives one validated verdict: `supported`, `contradicted` or `undetermined`.
- Deterministic code derives the supported option set; the model's overall answer does not override option verdicts.
- Passing requires an answerable result and exact equality between the independently supported set and the generated correct-answer set.
- Extra supported options, missing expected options, evidence conflicts and any undetermined option remain blocked.
- Conditional Tavily search remains limited to ordinary evidence insufficiency; ambiguity, malformed content and key disagreement do not become automatic passes.
- Raw provider responses and effective program summaries remain separately auditable.
- True/False behavior remains unchanged.

## Minimum post-merge test matrix

1. Existing True/False pass/block/cache/private-boundary cases.
2. Existing single-answer MCQ pass, key mismatch, ambiguity and insufficient-evidence cases if backward compatibility remains supported.
3. Multi-answer exact-set pass with at least two supported options.
4. Generated set missing one independently supported option: block.
5. Generated set containing one contradicted or undetermined option: block.
6. Independent verifier supporting an additional option: block as answer mismatch/ambiguity.
7. Same answer set in a different submission order: follow the teammate's canonical contract.
8. Conditional web recheck exact-set pass and still-insufficient block.
9. Student JSON/HTML never exposes the answer set before submission.
10. Correct submission scores and advances; partially correct submission follows the teammate's agreed scoring rule.
11. Audit/cache digest distinguishes different correct-answer sets for otherwise identical questions.
12. Old single-answer records remain readable if the merged implementation promises compatibility.

## Merge procedure

1. When the teammate reports the merge, run `git fetch origin` and `git log --oneline d040755..origin/main`. Record the new SHA and confirm it contains the reported change. If the update is visible only on a feature branch, inspect that diff to prepare the adapter and use the actual merged SHA for final integration.
2. Run `git diff --name-status d040755..origin/main` and inspect the changed parser, generator, grading, student payload/UI and tests. Record a concrete normalized question, a valid student submission and the expected score/next step. Confirm whether model prompt changes are needed by comparing the merged runtime contract with the existing verification prompt and response schema.
3. Test the merged SHA in a separate local checkout with isolated configuration. From the application directory, run `python -m pip check` and `python -m pytest -q tests validation_tests --junitxml=<baseline-results-path>` using that checkout's Python environment. Compare failed test IDs with the previous baseline. Smoke-test student startup and the teammate's own multi-answer flow with verification disabled so upstream defects can be identified independently.
4. Create a local integration branch from the verified SHA. Preserve the current worktree and its uncommitted evidence. Replay the six code/test commits `49c4f34` through `45b78d9` in chronological order, reviewing shared-file conflicts against the merged contract. Carry forward relevant documentation separately from code. Recheck the numeric-zero parsing fix against upstream before resolving an overlap.
5. Exercise the matrix above using the actual canonical data. Add new-contract regressions for answer-set agreement and disagreement, unchanged TF behavior, conditional web review and student payload privacy. Include duplicate, empty and out-of-range keys where the canonical contract requires rejection. Use local fixtures and fake providers to verify these cases before a live call.
6. Apply the adapter within the independent verification package and adjust the exercise hook only if the merged question-type contract requires it. Keep the expected set private, derive the supported set from validated option verdicts, and compare it exactly. Re-run the targeted suite first, then run `python -m pytest -q tests validation_tests --junitxml=<integration-results-path>` and compare failed IDs against step 3.
7. Inspect the final diff against the new SHA for only the intended verification changes. In a test environment with verification enabled, confirm a verified multi-answer question reaches the student, correct submission advances, and uncertain content remains withheld. Test conditional web approval on a controlled fixture. If the Coze Bot must be republished to match the new protocol, coordinate that step with the owner before live acceptance. Treat 4013 as a provider-side observation and retain the failed task status if it recurs.
8. Handoff includes the merged SHA, integration commit list, file scope, baseline and integration test results, and any outstanding live findings. GitHub PR/push requires the user's authorization. Docker/MySQL deployment follows the team lead's schedule.
