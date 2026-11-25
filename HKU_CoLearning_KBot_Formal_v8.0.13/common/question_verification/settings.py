"""Package-owned configuration; caller overrides take precedence."""
from ..config import env, env_bool, env_float

def configure(app):
    defaults = {
        "QUESTION_VERIFICATION_ENABLED": env_bool("QUESTION_VERIFICATION_ENABLED", False),
        "QUESTION_VERIFICATION_GENERATOR_MODEL": env("QUESTION_VERIFICATION_GENERATOR_MODEL"),
        "QUESTION_VERIFICATION_MODEL": env("QUESTION_VERIFICATION_MODEL"),
        "COZE_VERIFICATION_BOT_ID": env("COZE_VERIFICATION_BOT_ID"),
        "COZE_VERIFICATION_TOKEN": env("COZE_VERIFICATION_TOKEN"),
        "COZE_VERIFICATION_TIMEOUT": env_float("COZE_VERIFICATION_TIMEOUT", 45, 5, 120),
        "QUESTION_VERIFICATION_WEB_ENABLED": env_bool("QUESTION_VERIFICATION_WEB_ENABLED", False),
        "TAVILY_API_KEY": env("TAVILY_API_KEY"),
        "VERIFICATION_WEB_TIMEOUT": env_float("VERIFICATION_WEB_TIMEOUT", 12, 2, 30),
    }
    for name, value in defaults.items():
        app.config.setdefault(name, value)
