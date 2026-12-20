"""Run local, labelled Notes Lab page retrieval against an isolated SQLite snapshot."""
import argparse
from contextlib import closing
import gzip
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from flask import session

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from knowledge_service.repository import KnowledgeRepository
from student_app.app import create_app
from student_app.notes_lab import install, rows


def run(args, directory):
    with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(Path(directory) / "knowledge.db")) as dest:
            source.backup(dest)
    repo = KnowledgeRepository(directory)
    for path in args.add:
        repo.upload(path.read_bytes(), path.name)
    app = create_app(dict(TESTING=True, SECRET_KEY="offline", COZE_ENABLED=False,
                          SQLALCHEMY_DATABASE_URI="sqlite:///:memory:"))
    install(app, repo, str(ROOT / "models/bge-base-en-v1.5"))
    app.extensions["knowledge_client"] = repo
    client = app.test_client()
    with client.session_transaction() as login:
        login["student_username"] = "offline"
    count = 0
    for i, path in enumerate(args.datasets):
        dataset = json.loads(path.read_text(encoding="utf-8-sig"))
        for strategy in args.strategy:
            response = client.post("/api/notes/lab/import", json=dict(
                label=f"Set {i+1}", dataset=dataset, strategy=strategy, weight=0.5, depth=20))
            if not response.is_json or not response.json.get("ok"):
                raise RuntimeError(response.get_data(as_text=True))
            count += response.json["count"]
            print(path.name, response.json["totals"], flush=True)
    with app.test_request_context():
        session["student_username"] = "offline"
        results = list(rows())
    if len(results) != count:
        raise RuntimeError("Unexpected record count")
    for result in results:
        candidates = result["candidates"]
        for sentence in result["sentences"]:
            chunk = candidates[sentence["ref"] - 1]
            if not chunk["cited"] or sentence["text"] not in chunk["excerpt"]:
                raise RuntimeError(f"Misaligned evidence in {result['id']}")
    with gzip.open(args.output, "xt", encoding="utf-8") as stream:
        json.dump(results, stream, ensure_ascii=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("datasets", nargs="+", type=Path)
    parser.add_argument("--database", type=Path, default=ROOT / "data/windows-notes-test/knowledge/knowledge.db")
    parser.add_argument("--add", type=Path, action="append", default=[])
    parser.add_argument("--strategy", action="append", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists() or args.output.resolve() == args.database.resolve():
        parser.error("Use a fresh output path")
    with TemporaryDirectory() as directory:
        run(args, directory)
