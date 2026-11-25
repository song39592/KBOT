# Generated TF/MCQ verification integration

Implementation/configuration: common/question_verification/README.md. Results and limits: VERIFICATION_TEST_RESULTS.md.

This feature is disabled by default. Configure QUESTION_VERIFICATION_ENABLED=true, actual distinct model declarations, a distinct published COZE_VERIFICATION_BOT_ID, and existing Coze enabled credentials in ignored local configuration. Blank verifier-specific token reuses shared COZE_TOKEN. Do not paste credentials into chat or commit them.
The package owns protocol, prompt/schema, evidence, record model, settings, transport and gate. It reuses the team's shared transport through an independent non-streaming client and does not change shared AgentKind or student services/Notes.
The generator captures the exact provided context; validator input excludes generated key/explanation. Only answerable with matching reference key passes. Failed content is private pending_review; technical/protocol failure blocks with technical_error. A passed row binds to session, quiz digest, model declarations and web mode for caching/submission. Teacher-bank path remains unchanged; other types bypass this generated-question gate.
Private question_verification_records is additive. Student create_app registers it before create_all, including migrate with no exercise blueprint; existing Notes/bank models remain untouched. Rows record original generated key only for private comparison/audit; never expose this table publicly.
Web lookup remains disabled unless explicitly configured/authorized; requested failed lookup never silently degrades. No answer correction or teacher approval workflow is added.

Local validation used Python3.12/SQLite and mocked providers. Real provider calls need explicit consent to send selected course material/questions to external Coze. Do not assume the13000 baseline audit service uses this branch. Production deployment is deferred to team lead after all feature merges.

## Latest bounded live check (2026-11-25)
After explicit consent, exactly one real generation and one independent verification executed. Generation/parse/grounding succeeded with coze_quiz_agent. Verifier returned inconsistent option/overall judgements; gate rejected with technical_error/inconsistent_assessment. No live accepted-item claim. Next check published verifier prompt, without further automatic model calls or relaxed validation.
