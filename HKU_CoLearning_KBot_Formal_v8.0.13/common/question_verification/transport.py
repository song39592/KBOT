"""Separate verifier client without extending the team's shared AgentKind/router."""
from ..coze_transport import AgentConfig, AgentKind, CozeAgentRouter

class VerificationRouter:
    def __init__(self, generator_router, config):
        self.generator_router = generator_router
        enabled = bool(config.get("COZE_ENABLED"))
        token = (config.get("COZE_VERIFICATION_TOKEN") or config.get("COZE_TOKEN", "")) if enabled else ""
        self.verifier_config = AgentConfig(
            AgentKind.QUIZ, config["COZE_API_BASE"], token,
            config.get("COZE_VERIFICATION_BOT_ID", "") if enabled else "",
            config.get("COZE_VERIFICATION_TIMEOUT", 45), False,
        )
        # Non-streaming creation uses the existing persisted-message recovery.
        # This is an independent client/circuit, not the generator's request.
        self.client = CozeAgentRouter({AgentKind.QUIZ: self.verifier_config})

    def config(self, kind):
        return self.verifier_config if kind == "verification" else self.generator_router.config(AgentKind.QUIZ)

    def request(self, kind, prompt, user_id):
        if kind != "verification":
            raise ValueError("Only verifier requests are accepted here.")
        return self.client.request(AgentKind.QUIZ, prompt, user_id)
