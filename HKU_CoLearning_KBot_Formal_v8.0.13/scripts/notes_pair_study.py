"""Offline study of two-part questions. Run as python -m scripts.notes_pair_study."""
import argparse
import json
import re
import sqlite3
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

from openpyxl import load_workbook

from student_app.notes_pairs import Segment, example_index, propose, split_comparison
from student_app.notes_experiment import ExactBGE


def page_list(value):
    return list(dict.fromkeys(int(n) for n in re.findall(r"\d+", str(value))))


def replay(book_path, db, encoder):
    book = load_workbook(book_path, read_only=True, data_only=True)
    def selected(sheet):
        return [r for r in list(book[sheet].values)[1:] if r[0].endswith(" / V6-B")]
    runs, candidates, decisions = map(selected, ("Runs", "Candidates", "Decisions"))
    book.close()
    if not runs or len({r[15] for r in runs}) != 1:
        raise ValueError("Provide a V6 export for a single chapter")
    chunks = db.execute("SELECT id,page,text FROM chunks WHERE chapter_id=? ORDER BY position",
                        (runs[0][15],)).fetchall()
    valid = {(key, page) for key, page, _ in chunks}
    if not chunks or not all((r[12], r[3]) in valid for r in candidates):
        raise ValueError("Workbook does not match this knowledge index")
    index = example_index([Segment(page, text) for _, page, text in chunks])
    headings = {(r[14], r[2]): r[9] or "" for r in candidates}
    pools = defaultdict(list)
    for r in decisions:
        if r[5] or r[6] in {"Insufficient coverage gain", "Three passages selected"}:
            pools[r[9]].append(Segment(r[2], r[7], r[3], headings[r[9], r[3]]))
    output = []
    for r in runs:
        cited = page_list(r[4])
        route, parts, pair = propose(r[1], cited, pools[r[23]], index, encoder)
        pages = [s.page for s in pair] or cited
        expected = page_list(r[2])
        top8 = page_list(r[3])
        output.append(dict(case=r[25], question=r[1], route=route, parts=parts, evidence=[asdict(s) for s in pair],
                           top8=top8, first_two=top8[:2], baseline=cited, proposed=pages, expected=expected,
                           before=set(cited) == set(expected), after=set(pages) == set(expected)))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("books", nargs="+", type=Path)
    parser.add_argument("--database", type=Path, default=Path("data/windows-notes-test/knowledge/knowledge.db"))
    parser.add_argument("--model", type=Path, default=Path("models/bge-base-en-v1.5"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    encoder = ExactBGE(str(args.model.resolve()))
    db = sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        results = {file.stem: replay(file, db, encoder) for file in args.books}
    finally:
        db.close()
    for label, items in results.items():
        print(label, len(items), "V6-B", sum(r["before"] for r in items), "paired", sum(r["after"] for r in items))
        for row in items:
            if row["route"] != "unchanged":
                print(row["case"], row["route"], row["baseline"], row["proposed"], row["expected"])
    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
