# Independent generated-question verification

Internal package for generated True/False and single-answer MCQ. The teacher question bank intentionally keeps the existing trusted-bank path. Other types are unchanged.

## Boundaries
- protocol.py + schema/prompt: separate evidence-only judgement, strict response validation and comparison; never send generator answer/explanation to verifier.
- evidence.py: snapshot exactly the generator focus/references/term pairs; local generation snapshots all supplied material.
- models.py: additive private question_verification_records; team models and Notes tables unchanged.
- settings.py: feature/provider/web configuration; caller overrides win, disabled by default.
- transport.py: separate verifier client reuses existing Coze transport with non-streaming creation. Does not add an AgentKind or alter Notes/DeepSeek routing.
- gate.py: configuration adapter, private audit and session/digest/model/web-mode binding. Ownership-loss rollback retains completed audit without overwriting newer draft.

## Configuration
Set these only in ignored local env/service configuration:
QUESTION_VERIFICATION_ENABLED=true
QUESTION_VERIFICATION_GENERATOR_MODEL=<actual generator model name>
QUESTION_VERIFICATION_MODEL=<actual different verifier model name>
COZE_VERIFICATION_BOT_ID=<different published API Bot>
COZE_VERIFICATION_TOKEN=<optional; blank reuses COZE_TOKEN>
COZE_VERIFICATION_TIMEOUT=45

COZE_ENABLED and existing shared credentials must also be configured. The declared model names are checked for difference; code cannot discover/guarantee the underlying published Coze model identity. Never commit credentials.
Optional QUESTION_VERIFICATION_WEB_ENABLED=true additionally requires TAVILY_API_KEY; web search is disabled by default and never silently skips a requested failed lookup. At most one basic search/three results, no automatic generation retry.

## Integration and data
Student create_app calls init_app before create_all, including migration-only startup. Existing migrations register the additive model. Teacher/Notes models remain intact. Exercise hooks verify only generated supported types, persist audit in the claim transaction, bind active drafts and protect cache/submission. Public responses keep answer keys/evidence/private verdicts hidden.
For ordinary MCQ, the backend derives assessment/answer/issues from validated per-option verdicts; response_json stores the effective program summary. Special malformed/ambiguous wording/evidence-conflict checks take precedence. TF uses its existing logic. When web mode is enabled, only an ordinary insufficient-evidence MCQ triggers one bounded search and one recheck. A single-round raw_response is the retained model text; a two-round raw_response is a JSON envelope with initial, web_recheck and per-stage truncation flags. The envelope is byte-bounded for the MySQL TEXT audit column.
Content uncertainty -> pending_review/422; dependency or protocol error -> technical_error/503; only answerable and same key -> passed. No automatic answer correction, teacher approval UI or notification.
The stock browser sends string answers. Numeric submitted zero grading is an existing unrelated interface issue intentionally not modified.

## Limits and review
Schema/citation-ID checks do not prove semantic entailment or model correctness. A functional pass is not an accuracy measurement. Full Notes/question-bank/Home regression is required before PR. Defaults keep external AI and web activation user-controlled. Production Docker/MySQL deployment remains the team lead's later stage.
