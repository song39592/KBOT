# AI verification integration results — 2026-11-25

## Implemented scope
Generated True/False and single-answer MCQ gate, shared exact generation evidence, separate verifier client, strict JSON/schema/context consistency, private additive audit, passed-draft binding/cache/submission checks, content/technical errors, optional web lookup disabled by default. No teacher review UI/notification/automatic key correction.
Independent package common/question_verification; defaults disabled. Minimal hooks in student app initialization/exercise and generation evidence. Public numeric correct_index=0 parser fix is a separate commit and preserves global clean_text. Numeric submitted-answer grading and unrelated baseline issues intentionally unchanged.

## Verified
- Latest main baseline d040755: 194 passed,6 failed,30 subtests passed.
- Final implementation: 256 passed,6 failed,30 subtests passed (153.24s). Exact failing-case sets equal;62 new checks passed.
- Real local HTTP tests with explicitly fake verifier: TF/MCQ pass and subsequent submission/score/advance, content block422, invalid protocol503, cache reuse with no duplicate request, no answer/explanation leak. These do not claim real provider quality.
- Migration-only initialization retains team Notes/bank tables and registers additive verification table.
- Independent read-only reviewer found ownership-loss audit rollback; failing test reproduced it, minimal fix retains audit without overwriting newer owner's draft.146 targeted tests passed after fix; final full suite includes regression.
- 18 protected team files are byte-identical to baseline checkout: shared models/router/student services, Notes/DeepSeek/UI, teacher/bank, existing test_core and Notes tests, Home, Compose. Protected file evidence: diagnostics/verification-integration-2026-11-25/preserved-team-files.json.
- Python package syntax, pip check and diff whitespace check (Windows CR-at-EOL) pass.

## Real provider check after explicit user consent
User explicitly authorized sending selected ELEC6081 excerpts and generated questions to api.coze.com, limited to one generation and one verification. Both tasks executed once; no automatic retry/web search. Existing locally supplied credentials stayed in memory and were not printed/committed. Elapsed27.17s.
Generation source coze_quiz_agent; complete MCQ with numeric correct_index=0 passed parsing/grounding. Independent verifier returned B=undetermined but assessment=answerable/answerA, which violates the existing contract. Module correctly returned technical_error/inconsistent_assessment and did not allow this item. This proves real generator/verifier API connectivity, not an end-to-end accepted MCQ or model accuracy.
Private diagnostic: diagnostics/verification-integration-2026-11-25/live-module-check.json. No student session/history was changed (diagnostic used isolated in-memory app).
Earlier automatic approval rejection was resolved by explicit user material/destination consent. The limited authorization is now consumed; do not start more model tasks without a new agreed test scope. Next examine the verifier Bot published prompt/settings versus current contract; do not weaken gate or replace its verdict to force a pass.
Actual underlying model identity, provider reliability/semantic quality, real vector inference, and production Docker/MySQL remain unvalidated. Team lead schedules deployment after all functions merge.

## Merge/handoff
Local branch codex/question-verification from d040755 in D:/HKUSystem/KBOT-ai-verification-2026-11-25. Original D:/HKUSystem/KBOT, audit baseline and yesterday's verification copy retained. No push/PR/merge or production change.
Local commits separate parser fix, independent package, and exercise integration/tests/docs. Before an authorized PR, refresh main, review shared hook diffs, rerun relevant baseline comparisons, exclude env/runtime/venv. Feature uses additive registration via student create_app, including existing migrate startup. Keep Notes four tables and notes_router. Never replace team modules with old copies.
This checkout skipped LFS model weights and is not a fully packaged teacher deployment. The only currently live13000 audit site is still the unchanged baseline; do not mistake it for this new branch.

## Published verifier prompt checked (2026-11-25)
Read-only Chrome UI inspection selected published history version7711669752620138501 (2026-11-24 19:17, API Success), with prompt/settings disabled/read-only. Published GPT-4o settings:temperature0.1/top-p1/context0/max1024/Text.
The published prompt explicitly already requires exactly one supported and ALL others contradicted for answerable, otherwise insufficient evidence (subject to listed exceptions). This matches the local guard. Therefore this captured inconsistency is an instruction-adherence failure, not evidence the base rule was absent from the published version. Additional local consistency examples are absent from published prompt, but their absence does not establish the cause or that publishing them fixes it.
No prompt/config edit, Revert, Publish, debug send or new model call was performed. Diagnostics:published-verifier-review.json. Subsequent approved decision: move mechanical MCQ aggregation to deterministic code from independent per-option verdicts. Such a change must preserve raw responses and never invent evidence or change per-option verdicts; do not silently implement it as an answer repair. User subsequently agreed to the four small implementation steps below.

## Web-evidence small step1
Added an unconnected pure MCQ aggregation helper:8 new cases;39 tests passed including protocol tests. No provider/search calls or active-route change. Previous full-suite result256passed/6baseline failures predates these8 cases and was not rerun for this isolated helper. Next step is separate integration preserving raw results and special conflict/malformed checks.

## Web-evidence small step2
Integrated deterministic aggregation only for ordinary MCQ in verify_question. Raw model content remains in raw_response; validated program summary is separately stored through response_json. Per-option verdicts and generator key remain unchanged. needs_web_evidence marks ordinary insufficient MCQ evidence for the future conditional follow-up. Special malformed/ambiguous/conflicting-evidence results retain precedence; TF remains unchanged. Both raw and effective responses satisfy the original schema, and required citations cannot be removed by aggregation. Strict validate_response defaults remain available.
13 new regression cases; complete verification-specific suite:83 passed in5.06s, including local HTTP with fake verifier. Core mixed-unknown/multiple-supported/all-contradicted cases were reproduced failing before integration; derived summary citation boundary was also tested red then green. Full repository suite was not rerun for this step. No real provider/search requests, GitHub changes or Coze changes. Conditional web retry is not implemented yet; next is step3 with offline substitutes.

## Web-evidence small step3
Conditional follow-up now runs only after an ordinary MCQ first pass produces insufficient evidence and web mode supplies a backend search callback. It performs at most one bounded search and one recheck. Decisive first passes, TF and special malformed/ambiguous/conflicting-evidence results do not search. Recheck uncertainty, ambiguity or key disagreement stays blocked; search and verifier failures fail closed.

The final request retains course and web evidence. Single-round raw_response remains retained text. Two-round audit uses a byte-bounded JSON envelope containing initial, web_recheck and truncation flags; a failed second transport records null and clears the effective response, avoiding stage mismatch. Reviewer findings for malformed-response audit loss and MySQL TEXT overflow were reproduced by four failing tests and fixed. Complete verification-specific suite:89 passed in5.28s. Final full suite:283 passed,6 same baseline failures,30 subtests passed in148.56s. No real model/search request, GitHub change or Coze change.

## Limited real web-evidence acceptance — 2026-11-26
After explicit authorization, the existing ELEC6081 MCQ was reused with no new generation. One Tavily basic search returned three HTTPS sources, then one published Coze verifier task ran. The validated effective response was assessment=answerable, answer=A, issues=[], matching the private generated key A; final status passed. The request contained R1-R4/F1/T1 plus W1-W3, all four option assessments were present, raw verifier output was retained, and the diagnostic contained no configured secret values. Elapsed11.75s. Private diagnostic: D:/HKUSystem/diagnostics/verification-integration-2026-11-25/live-web-recheck-2026-11-26-run3.json.

The verifier cited only course evidence (A:R1/F1, B:R2, C:R3, D:R4), not W1-W3. Therefore this run validates the one-search/one-recheck transport, request composition, response validation and pass decision, but does not show that web evidence caused the answer to change. To honor the one-verifier-call limit, the run began from the previously retained failed item and did not repeat a live initial verification; offline step3 tests cover automatic triggering. No student session/history, GitHub remote or Coze configuration changed.

Dr. Wu subsequently confirmed that a web-assisted verification which passes and agrees with the generated key should be displayed directly to students; uncertain/conflicting/invalid questions stay blocked for teacher checking. Current GitHub main still uses a single integer correct_index for MCQ, so this implementation intentionally remains TF plus single-answer MCQ. Multi-answer MCQ support is deferred until the team's data contract is merged, then only this independent module and its minimum boundary should be adapted.

The implementation was replayed onto a fresh local branch from current origin/main d040755. Fresh baseline:194 passed,6 failed,30 subtests. Replayed implementation: verification-specific89 passed in5.20s; full suite283 passed,6 identical baseline failures,30 subtests in158.04s. No remote push/PR/merge.
