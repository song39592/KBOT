# PROJECT_CONTEXT

## Current work and acceptance
2026-11-25 user authorized minimal numeric-zero model-index fix and modular AI verification integration after baseline audit. Scope generated TF/single-answer MCQ only; preserve Notes, teacher bank, Home and deployment. No remote push/PR/merge or production changes authorized.

## Paths and version
Current integration worktree C:/Users/41839/.codex/worktrees/32b8/KBOT on branch codex/question-verification-current; base is current GitHub main d040755b2556299043542cc41497b668c7f0b0c6. App subdir HKU_CoLearning_KBot_Formal_v8.0.13.
Original D:/HKUSystem/KBOT, previous D:/HKUSystem/KBOT-ai-verification-2026-11-25 and old KBOT-verification-dev are preserved. No remote push/PR/merge has been performed.

## Decisions and modules
common/question_verification owns protocol/schema/prompt, exact evidence snapshots, private audit model, settings, independent client and gate. No modifications to team common/models.py, common/coze_transport.py, student_app/services.py, Notes/DeepSeek/bank/Home/test_core.py.
Student init registers additive model before create_all, including migration-only startup. Exercise only hooks after generated TF/MCQ, cache and submission. Bank path trusted/bypasses; other types unchanged. Separate verifier adapter uses existing QUIZ transport in independent client with streamFalse, leaving shared AgentKind unchanged.
Default feature/web off. Only answerable+same key passes; content pending_review, protocol/service technical_error. Model declarations checked but not proven actual identity. No automatic answer correction/teacher approval/notification.
Public _index fix preserves numeric0 locally; global clean_text and numeric submitted0 grading left unchanged by scope.

Dr. Wu confirmed on2026-11-26: when initial course-only verification fails solely for insufficient evidence, a later web-assisted verification that is answerable and agrees with the generated key should be shown directly to students; it does not wait for teacher approval. Uncertain/conflicting/invalid results remain blocked for teacher checking. Current main represents MCQ with one integer correct_index, so this branch supports TF and current single-answer MCQ only. Do not speculate a multi-answer schema; after the team merges that feature, adapt only common/question_verification and the minimum integration boundary against the new contract.

## Verified
Current GitHub main d040755 baseline:194passed/6failed/30subtests. Current branch final:283passed/6samefailures/30subtests in158.04s; complete verification-specific suite89passed in5.20s. Actual HTTP with fake verifier tests pass/block/error/cache/private boundary and post-pass score/advancement.18 protected team files were byte-identical in the original comparison; recheck current diff boundaries before merge. Package dependencies install cleanly in ignored local .venv and pip check passes.
Read-only independent reviewer found audit loss on generation ownership rollback; regression failed then fixed. Completed audit preserved without replacing newer draft. No other concrete important finding.

## Pending and next step
User explicitly approved ELEC6081 excerpts/questions to api.coze.com, max1generation+1verification. Both now executed once,27.17s: generation_source=coze_quiz_agent, correct_index0 parsed/grounded; verifier B=undetermined plus overallanswerable/A => correctly rejected technical_error/inconsistent_assessment. Diagnostic live-module-check.json. No paid retry/web, no student progress changed. Prior automatic rejection resolved through user consent; limited allowance consumed.
Published snapshot verified same base rules; user approved deterministic MCQ aggregation and conditional web follow-up in small offline steps. Do not force-pass, rewrite option verdicts or silently retry. This is successful API connectivity, not accepted realMCQ or model accuracy. Credentials not printed/committed.

No live service currently on this new branch. Existing baseline audit site13000/15000/18000/15100 belongs to unchanged audit checkout, not new implementation. Old development8000/5100 also not this branch. Future runtime must isolate ports/data and recheck process status.
Git LFS weights skipped; new checkout is not full vector/teacher deployment bundle. Docker/MySQL deployment deferred by team lead until all features merge.

## Evidence and merge
App QUESTION_VERIFICATION.md and VERIFICATION_TEST_RESULTS.md; plan docs/superpowers/plans/2026-11-25-question-verification.md.
Diagnostics D:/HKUSystem/diagnostics/verification-integration-2026-11-25: full-suite-final.xml/log, baseline-comparison.json, preserved-team-files.json. No separate defect backlog for unrelated group issues.
Local commits separate parser fix, package, minimal integration. Before authorized PR refresh main, review only feature diffs, preserve group Notes tables/router/test files, re-test baseline failure set. No whole-file overwrite or credentials/runtime/LFS pointer deployment. Group reviewer merges; deployment is later separate authorization.

## 已发布验证Bot只读核查（2026-11-25）
发布版本7711669752620138501（11-24 19:17/API Success）只读快照确认基础汇总规则已发布；模型GPT-4o，温度0.1/top-p1/上下文0/最大1024/Text。实际不一致返回不能归因为规则未发布。未修改Coze配置或再次调用模型。诊断published-verifier-review.json。

## 联网补证小步实施进度（2026-11-26）
用户同意方向并要求因额度不足拆小步，计划docs/superpowers/plans/2026-11-25-web-evidence-small-steps.md。
第1步已完成：aggregation.py纯函数从逐项verdict计算汇总，不读取生成答案或改变逐项判断。
第2步已完成：verify_question启用程序汇总；原始模型输出保存raw_response，程序结论保存response_json，needs_web_evidence仅标记单选普通证据不足。原始schema/引用/覆盖校验和特殊异常优先，汇总后再次校验schema；TF保持原判断。13项新增回归与全部验证模块专项合计83通过（5.06s），包含本地HTTP替身测试。未重跑全仓库套件，旧256通过/6基线失败结果早于本步骤。未调用真实模型或搜索服务。
第3步已完成：仅普通单选首轮证据不足且开关开启时执行至多1次搜索/3来源和1次复核；TF、首轮可判定题和特殊异常不搜索。补证后仍不足、多解或key不一致不放行；搜索/复核失败按技术错误处理。双轮原文以有界JSON envelope审计，第二轮无返回显式为null，避免请求/响应错配及MySQL TEXT超限。专项89通过；最终全套283通过/6项与既有基线相同失败/30子测试。

第4步已完成：经用户明确授权，复用既有ELEC6081单选题，实际generation=0/search=1/verification=1。Tavily basic search返回3个HTTPS来源，已发布Coze验证器返回answerable/A/无issues，与生成key A一致，最终passed，耗时11.75s，诊断未含凭据。验证器逐项仅引用课程证据R1-R4/F1，未引用W1-W3，因此该次证明搜索、请求拼装、复核协议和直接放行路径可运行，但不能证明网页证据对结论有因果作用。为遵守一次复核额度，本次没有实时重复首轮验证；自动触发由第3步离线测试覆盖。诊断D:/HKUSystem/diagnostics/verification-integration-2026-11-25/live-web-recheck-2026-11-26-run3.json。
