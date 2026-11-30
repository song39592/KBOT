from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_dockerignore_excludes_credentials_and_local_runtime_state():
    dockerignore = ROOT / ".dockerignore"
    assert dockerignore.is_file(), "Docker build context must define .dockerignore"

    rules = {
        line.strip()
        for line in dockerignore.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    required = {
        ".env",
        ".env.*",
        "!.env.example",
        ".venv/",
        "data/",
        "__pycache__/",
        ".pytest_cache/",
        "*.py[cod]",
        "*.log",
        "*.db",
    }
    assert required <= rules


def test_dockerignore_keeps_runtime_source_and_migrations():
    rules = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "common/" not in rules
    assert "student_app/" not in rules
    assert "teacher_app/" not in rules
    assert "knowledge_service/" not in rules
    assert "migrations/" not in rules
