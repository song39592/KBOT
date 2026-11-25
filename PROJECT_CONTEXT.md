# PROJECT_CONTEXT

## Current work and acceptance
2026-11-25 user authorized minimal numeric-zero model-index fix and modular AI verification integration after baseline audit. Scope generated TF/single-answer MCQ only; preserve Notes, teacher bank, Home and deployment. No remote push/PR/merge or production changes authorized.

## Paths and version
Working branch codex/question-verification at D:/HKUSystem/KBOT-ai-verification-2026-11-25; base d040755b2556299043542cc41497b668c7f0b0c6. App subdirHKU_CoLearning_KBot_Formal_v8.0.13.
Baseline D:/HKUSystem/KBOT-upstream-audit-2026-11-25 remains clean. Original D:/HKUSystem/KBOT and old KBOT-verification-dev preserved.

## Decisions and modules
common/question_verification owns protocol/schema/prompt, exact evidence snapshots, private audit model, settings, independent client and gate. No modifications to team common/models.py, common/coze_transport.py, student_app/services.py, Notes/DeepSeek/bank/Home/test_core.py.
Student init registers additive model before create_all, including migration-only startup. Exercise only hooks after generated TF/MCQ, cache and submission. Bank path trusted/bypasses; other types unchanged. Separate verifier adapter uses existing QUIZ transport in independent client with streamFalse, leaving shared AgentKind unchanged.
Default feature/web off. Only answerable+same key passes; content pending_review, protocol/service technical_error. Model declarations checked but not proven actual identity. No automatic answer correction/teacher approval/notification.
Public _index fix preserves numeric0 locally; global clean_text and numeric submitted0 grading left unchanged by scope.

## Verified
Baseline194passed/6failed/30subtests. Final256passed/6samefailures/30subtests;62 new checks passed.146 targeted pass after review fix. Actual HTTP with fake verifier tests pass/block/error/cache/private boundary and post-pass score/advancement.18 protected team files byte-identical to baseline. Package syntax, dependency and diff checks passed.
Read-only independent reviewer found audit loss on generation ownership rollback; regression failed then fixed. Completed audit preserved without replacing newer draft. No other concrete important finding.

## Pending and next step
User explicitly approved ELEC6081 excerpts/questions to api.coze.com, max1generation+1verification. Both now executed once,27.17s: generation_source=coze_quiz_agent, correct_index0 parsed/grounded; verifier B=undetermined plus overallanswerable/A => correctly rejected technical_error/inconsistent_assessment. Diagnostic live-module-check.json. No paid retry/web, no student progress changed. Prior automatic rejection resolved through user consent; limited allowance consumed.
Published snapshot now verified same base rules; next decide deterministic MCQ aggregation; do not force-pass, rewrite verdicts or silently retry. This is successful API connectivity, not accepted realMCQ or model accuracy. Credentials not printed/committed.

No live service currently on this new branch. Existing baseline audit site13000/15000/18000/15100 belongs to unchanged audit checkout, not new implementation. Old development8000/5100 also not this branch. Future runtime must isolate ports/data and recheck process status.
Git LFS weights skipped; new checkout is not full vector/teacher deployment bundle. Docker/MySQL deployment deferred by team lead until all features merge.

## Evidence and merge
App QUESTION_VERIFICATION.md and VERIFICATION_TEST_RESULTS.md; plan docs/superpowers/plans/2026-11-25-question-verification.md.
Diagnostics D:/HKUSystem/diagnostics/verification-integration-2026-11-25: full-suite-final.xml/log, baseline-comparison.json, preserved-team-files.json. No separate defect backlog for unrelated group issues.
Local commits separate parser fix, package, minimal integration. Before authorized PR refresh main, review only feature diffs, preserve group Notes tables/router/test files, re-test baseline failure set. No whole-file overwrite or credentials/runtime/LFS pointer deployment. Group reviewer merges; deployment is later separate authorization.

## 已发布验证Bot只读核查（2026-11-25）
已选中发布版本7711669752620138501（11-24 19:17/API Success）的只读快照，确认单选汇总规则与本地一致；模型GPT-4o，温度0.1/top-p1/上下文0/最大1024/Text。实际返回违反了已发布规则，不能归因为关键规则未发布。额外本地例子未在发布提示末尾，但不能证明补上会修复。未编辑/恢复/发布/发消息/调用模型。待用户决定是否将机械汇总职责改为程序确定性计算，逐项证据判断仍由独立AI负责；不得自动修正逐项判断或强行放行。诊断published-verifier-review.json。

## 联网补证小步实施进度（2026-11-25）
用户同意联网补证方向，并要求因额度不足拆小步。已保存4步计划docs/superpowers/plans/2026-11-25-web-evidence-small-steps.md。
第1步完成：独立aggregation.py从已验证的逐项verdict计算汇总结论和needs_web_evidence；不读取生成答案、不改变逐项判断、不调用外部服务。8项新增用例，连同协议测试39通过。现有protocol/gate没有接入该函数，网站行为未改变，联网仍未启用。
第2步待做：保留原始响应，先完成schema/引用/特殊异常检查，再接入汇总；不能覆盖畸形题/证据冲突，判断题逻辑保持原样。第3步条件联网与至多一次复核先离线测试；第4步另定额度/材料目的地授权后限量实测。当前不追加任何模型或搜索调用。
