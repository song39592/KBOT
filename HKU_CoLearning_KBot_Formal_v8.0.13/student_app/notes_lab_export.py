"""Local experiment workbook. Keep independent attempts as well as latest-per-case results."""
from io import BytesIO
from statistics import mean

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def pages(values):
    return ", ".join(map(str, values)) or "—"


def workbook(runs):
    book = Workbook()
    book.remove(book.active)

    def sheet(name, headers, widths):
        tab = book.create_sheet(name)
        tab.freeze_panes = "C2"
        tab.sheet_view.showGridLines = False
        tab.append(headers)
        for i, width in enumerate(widths, 1):
            tab.column_dimensions[get_column_letter(i)].width = width
        for c in tab[1]:
            c.fill = PatternFill("solid", fgColor="153852")
            c.font = Font(color="FFFFFF", bold=True)
            c.alignment = Alignment(vertical="center", wrap_text=True)
        tab.row_dimensions[1].height = 38
        return tab

    def add(tab, values, height=48):
        tab.append(values)
        n = tab.max_row
        tab.row_dimensions[n].height = height
        for i, value in enumerate(values, 1):
            cell = tab.cell(n, i)
            if isinstance(value, str):
                # Force literal text even for questions/excerpts starting with '='.
                cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)
                cell.data_type = "s"
            if isinstance(value, float):
                cell.number_format = "0.000"
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if n % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="EAF5F5")

    groups = {}
    cases = {}
    for r in runs:
        group = r["label"] + " · " + r["build"]
        groups.setdefault(group, {}).setdefault(r["case"], r)
        cases.setdefault(r["case"], r)
    summary = sheet("Overview", ["Experiment · code hash", "Unique cases", "Labelled incl. no page",
        "Positive cases", "Mean Recall@8", "MRR@8", "Mean citation recall", "Mean citation precision",
        "Exact page sets incl. no page", "Mean search ms"], [38,14,19,14,17,14,18,18,19,15])
    comparison = sheet("Compare", ["Question", "Knowledge point", "Expected", "Chapter ID"] +
        [g + " | cited pages / diagnosis" for g in groups], [54,22,15,28]+[36]*len(groups))
    results = sheet("Runs", ["Experiment", "Question", "Expected", "Top 8 pages", "Cited pages", "Diagnosis",
        "Recall@8", "RR@8", "Citation recall", "Citation precision", "Search ms", "Answer ms", "Method",
        "Answer", "Knowledge point", "Chapter ID", "Backend", "Fusion", "Source", "Evidence status",
        "UTC", "Build", "Replay", "Run ID", "Case ID", "Test ID", "Category", "Expected answer"], [20,52,14,26,16,24,13,12,13,14,12,12,22,68,20,24,17,17,20,15,24,15,10,32,30,12,18,65])
    candidates = sheet("Candidates", ["Experiment", "Question", "Rank", "Page", "Cited", "Relevance",
        "Selection score", "Lexical", "Semantic", "Section", "Excerpt", "File", "Chunk ID", "Build", "Run ID",
        "Question rank", "Topic match", "Topic rank score"], [20,42,9,9,10,13,13,12,12,26,75,32,28,15,32,14,14,14])
    evidence = sheet("Sentences", ["Experiment", "Question", "Page", "Top 8 rank", "Score", "Selected sentence",
        "Method", "Build", "Run ID"], [20,42,10,12,12,74,24,15,32])
    decisions = sheet("Decisions", ["Experiment", "Question", "Page", "Rank", "Score", "Kept",
        "Reason", "Evidence", "Build", "Run ID", "Test ID", "Weighted coverage", "Quality adjustment",
        "Matched terms", "Focus terms", "New terms", "Utility", "Pick order", "Topic bonus"],
        [20,42,10,10,12,10,30,70,15,32,12,16,16,30,25,25,12,10,12])
    pool = sheet("Pool", ["Experiment", "Question", "Pool rank", "Page", "Relevance", "Top 8 rank", "Chunk ID",
        "Build", "Run ID"], [20,42,12,10,14,12,30,15,32])
    topics = sheet("Knowledge point", ["Experiment", "Test ID", "Topic", "Question", "Decision",
        "Question-only pages", "Final candidates", "Assisted pages", "Extra lookup", "Added page",
        "Resolved question", "Rank bonus", "Run ID"], [26,12,24,50,28,24,24,20,12,12,50,12,28])
    for group, by_case in groups.items():
        latest = list(by_case.values())
        labelled = [r for r in latest if r["expected"] is not None]
        positive = [r for r in labelled if r["expected"]]
        metrics = [mean(r[k] for r in positive) if positive else None for k in
                   ("recall", "reciprocal_rank", "citation_recall", "precision")]
        add(summary, [group, len(latest), len(labelled), len(positive), *metrics,
                      sum(set(r["cited"]) == set(r["expected"]) for r in labelled),
                      mean(r["retrieval_ms"] for r in latest)])
    for key, r in cases.items():
        cells = []
        for by_case in groups.values():
            item = by_case.get(key)
            cells.append(pages(item["cited"]) + " | " + item["diagnosis"] if item else "Not run")
        add(comparison, [r["question"], r["topic"], pages(r["expected"]) if r["expected"] is not None else "",
                         r["chapter"], *cells], 66)
    for r in runs:
        start, end = [r["label"], r["question"]], [r["build"], r["id"]]
        add(results, [*start, pages(r["expected"]) if r["expected"] is not None else "", pages(r["pages"]),
            pages(r["cited"]), r["diagnosis"], r["recall"], r["reciprocal_rank"], r["citation_recall"],
            r["precision"], r["retrieval_ms"], r["answer_ms"], r["method"], r["answer"], r["topic"],
            r["chapter"], r["backend"], r["fusion"], r["source"], r["status"], r["time"], r["build"],
            r["replay"], r["id"], r["case"], *[r.get("sample", {}).get(k) for k in ("id", "category", "expected_answer")]], 100)
        audit = r.get("topic_audit")
        if audit:
            add(topics, [r["label"], r.get("sample", {}).get("id"), r["topic"], r["question"],
                         audit["reason"], pages(audit["original"]), pages(r["pages"]),
                         pages(audit["assisted"]), audit["extra_search"], audit.get("added"),
                         audit["effective"], audit["bonus"], r["id"]], 78)
        ranks = {}
        for c in r["candidates"]:
            ranks[c["chunk_id"]] = c["reference_id"]
            add(candidates, [*start, c["reference_id"], c["page"], c["cited"], c["score"], c["selection"],
                c["lexical"], c["semantic"], c["section"], c["excerpt"], c["source_file"], c["chunk_id"], *end,
                c.get("question_rank"), c.get("topic_match"), c.get("topic_rank_score")], 105)
        for d in r.get("decisions", []):
            add(decisions, [*start, r["pages"][d["ref"]-1], d["ref"], d["score"],
                            d["kept"], d["reason"], d["text"], *end, r.get("sample", {}).get("id"),
                            d.get("coverage"), d.get("quality"), ", ".join(d.get("hits", [])),
                            ", ".join(d.get("focus", [])), ", ".join(d.get("gain") or []),
                            d.get("utility"), d.get("order"), d.get("topic_bonus")], 110)
        for s in r["sentences"]:
            add(evidence, [*start, r["pages"][s["ref"]-1], s["ref"], s["score"], s["text"], r["method"], *end], 80)
        for i, c in enumerate(r["pool"], 1):
            add(pool, [*start, i, c["page"], c["relevance"], ranks.get(c["chunk_id"]), c["chunk_id"], *end])
    for tab in book:
        tab.auto_filter.ref = tab.dimensions
    guide = sheet("Guide", ["Field", "Interpretation"], [30,90])
    for pair in [
        ("Overview & Compare", "Latest run per chapter ID + normalized topic + question, per label and code hash. Runs retains all attempts. Compare identical case sets."),
        ("Expected", "Blank = unlabelled. Dash = no citation expected. All listed pages are required. Exact pages does not assess factual correctness or highlights."),
        ("Metrics", "Means over positive cases only. Recall = fraction of required pages found. RR = reciprocal rank of first expected page, zero if absent. Precision = correct unique pages / cited unique pages, zero if no citation."),
        ("Pool & Candidates", "Pool is sorted before diversity selection. Top 8 ranks count chunks, so a page may occur twice. Relevance includes adjustments. Selection score includes diversity penalties."),
        ("Sentences", "V1/V2 use lexical scores. V3 scores whole passages. Search time includes local HTTP, excluding answer selection. Replays use current retrieval and local answers only."),
        ("Knowledge point", "V4 logs the original and final candidates. A topic lookup may supply an additional chunk. Topic rank score orders chunks. Topic bonus affects eligible passage utility only."),
        ("Decisions", "V3 Score combines weighted term coverage, rank, phrase and quality signals. Utility adds coverage gained at selection. Pick order is blank for rejected passages. V1 has no decision trace.")]:
        add(guide, list(pair))
    stream = BytesIO()
    book.save(stream)
    stream.seek(0)
    return stream
