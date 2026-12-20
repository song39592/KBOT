"""Independent generated-question verification. Disabled by default."""
def init_app(app):
    from .settings import configure
    from . import models  # Register additive tables before migration/create_all.
    configure(app)
