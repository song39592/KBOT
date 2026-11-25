# Independent Question Verification Implementation Plan

> **For agentic workers:** Use executing-plans inline; fresh whole-branch review before completion.

**Goal:** On latest main d040755, independently gate generated TF/MCQ while preserving Notes, teacher bank and Home.
**Architecture:** Internal common/question_verification package owns protocol, evidence, settings, model and gate. Existing Coze transport and student services remain unchanged; a package-local adapter uses a separate configured Coze client for the verifier. Exercise retains only gate hooks. Student init registers the additive audit model even for migration-only startup.
**Tech Stack:** Existing Python/Flask/SQLAlchemy/requests; jsonschema>=4.20,<5.
**Spec:** User-approved minimal module separation and D:/HKUSystem/MERGE_PLAN_2026-11-25.md. No remote writes or deployment.

## Constraints
Only TF/MCQ gate; teacher bank bypass preserved. No teacher review UI, automatic key repair, Notes/teacher bank/Home behavior changes. Feature disabled by default. Never log credentials. Do not fix numeric submitted zero or unrelated baseline failures. Public parser fix local to _index; do not alter clean_text. Preserve baseline copy.

## Review focus
Cached/submitted drafts cannot bypass enabled gate; changed web/model settings invalidate binding. Invalid or failed dependencies persist a private technical error and release lock. Generator answers stay out of verification prompt. Old tables/Notes records retained. Notes/services/models/test_core tracking files should remain byte-identical to latest main.

### Task 1: Numeric-zero model index
- [x] New tests/test_verification_parser_regression.py reproduces numeric0 rejection, tests TF/MCQ and matching parser; existing clean_text behavior preserved.
- [x] Run failing test; change _index only; run relevant parser/Notes/bank tests; local commit only this fix/tests.

### Task 2: Independent verification package
- [x] Port existing reviewed protocol/schema/prompt and gate regressions as failing tests using new package path.
- [x] Add protocol.py, evidence.py, models.py, gate.py, settings.py, transport.py and package initializer; do not modify common/models.py or student_app/services.py or common/coze_transport.py.
- [x] Add generated evidence snapshots and existing prompt constraints with no generator contract change; package-local persistence owns audit rows.
- [x] Register model/settings in student create_app before create_all; add minimal exercise gate hooks, cached/submission checks and request-bound audit.
- [x] Run new tests plus Notes/bank/routing; commit module and integration separately if reviewable.

### Task 3: Final validation and handoff
- [x] Full suite against 194-pass/6-fail baseline; no added failures. Real local HTTP with fake/offline verifier for pass/block, Notes/teacher bank/Home unchanged. No paid calls unless required and explicitly explained.
- [x] Fresh reviewer assesses branch diff and boundaries; meaningful fixes reproduce fail then pass.
- [x] Update PROJECT_CONTEXT and docs with actual outcomes/limits, changed files and merge steps. Local commits and branch only; no push/PR/merge.

## Actual completion notes
Public parser fix committed separately; independent package uses existing shared three-Agent router without editing it. Final suite256passed/6unchangedfailures/30subtests;18 protected team files unchanged. Real HTTP fake-verifier flow passed; independent review audit-loss finding fixed RED→GREEN. Real external Coze check did not execute because auto-review requires explicit course-material/destination consent. No remote writes.

Live follow-up after explicit user authorization:1generation+1verification, generation succeeded, gate rejected inconsistent verifier output. No retries; see actual diagnostic/report.
