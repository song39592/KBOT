"""Local experiment workbook. Keep independent attempts as well as latest-per-case results."""
from io import BytesIO
from statistics import mean, median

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
        "Positive cases", "Mean Recall@K", "MRR@K", "Mean citation recall", "Mean citation precision",
        "Exact page sets incl. no page", "Mean search ms"], [38,14,19,14,17,14,18,18,19,15])
    budgets = sheet("Candidate budgets", [
        "Experiment", "Mean K", "Mean unique pages", "All targets retrieved", "Positive cases",
        "Multi-page cases", "Multi-page exact", "Multi-page complete", "Extra page rate",
        "No-page cases", "False citation rate", "Mean search ms", "Mean answer ms", "Median total ms",
        "Mean process MiB", "Max sampled MiB", "Exact (all)", "Cases",
        "Complete + extra rate", "Multi-page complete rate", "Multi-page exact rate"
    ], [36,12,17,18,14,16,16,18,14,14,15,15,15,15,16,16,13,10,18,18,18])
    budgets.row_dimensions[1].height = 54
    budgets.freeze_panes = "B2"
    with_routes = any(r.get("routes") for r in runs)
    if with_routes:
        flow = sheet("Route summary", [
            "Experiment", "Cases", "Route recorded", "Route applied", "Changed citations",
            "Gained exact", "Lost exact", "Independent cases", "Extra hybrid calls", "Mean route ms",
            "Mean extra chunks", "Exact (all)", "Labelled"
        ], [36,12,14,15,15,14,14,16,14,16,16,12,12])
        route_log = sheet("Subquestions", [
            "Experiment", "Test ID", "Question", "Outcome", "Route", "Query", "Route pages",
            "Independent match", "Match cosine", "Example anchor", "Selected page", "Excerpt",
            "Original cited", "Final cited", "Expected", "Initial K", "Union K", "Branch search ms",
            "Branch scoring ms", "Run ID", "Retained passages"
        ], [23,12,52,31,24,45,22,16,14,16,13,75,16,16,16,11,11,16,16,34,15])
        flow.row_dimensions[1].height = route_log.row_dimensions[1].height = 52
    by_type = sheet("By category", ["Experiment", "Category", "Cases", "Exact", "Recall@K", "MRR@K",
        "Citation recall", "Precision", "Mean search ms"], [40,20,12,12,14,14,16,14,18])
    questions = sheet("Dataset", ["Test ID", "Category", "Knowledge point", "Question", "Reference answer",
        "Target pages", "Chapter"], [13,18,26,55,62,15,34])
    comparison = sheet("Compare", ["Question", "Knowledge point", "Expected", "Chapter ID"] +
        [g + " | cited pages / diagnosis" for g in groups], [54,22,15,28]+[36]*len(groups))
    results = sheet("Runs", ["Experiment", "Question", "Expected", "Candidate pages", "Cited pages", "Diagnosis",
        "Recall@K", "RR@K", "Citation recall", "Citation precision", "Search ms", "Answer ms", "Method",
        "Answer", "Knowledge point", "Chapter ID", "Backend", "Fusion", "Source", "Evidence status",
        "UTC", "Build", "Replay", "Run ID", "Case ID", "Test ID", "Category", "Expected answer"], [20,52,14,26,16,24,13,12,13,14,12,12,22,68,20,24,17,17,20,15,24,15,10,32,30,12,18,65])
    candidates = sheet("Candidates", ["Experiment", "Question", "Rank", "Page", "Cited", "Relevance",
        "Selection score", "Lexical", "Semantic", "Section", "Excerpt", "File", "Chunk ID", "Build", "Run ID",
        "Question rank", "Topic match", "Topic rank score", "BM25", "Sparse rank", "Dense rank", "RRF", "Fusion rank"], [20,42,9,9,10,13,13,12,12,26,75,32,28,15,32,14,14,14,12,12,12,12,12])
    evidence = sheet("Sentences", ["Experiment", "Question", "Page", "Candidate rank", "Score", "Selected sentence",
        "Method", "Build", "Run ID"], [20,42,10,12,12,74,24,15,32])
    decisions = sheet("Decisions", ["Experiment", "Question", "Page", "Rank", "Score", "Kept",
        "Reason", "Evidence", "Build", "Run ID", "Test ID", "Weighted coverage", "Quality adjustment",
        "Matched terms", "Focus terms", "New terms", "Utility", "Pick order", "Topic bonus",
        "V3 base", "Passage cosine", "Semantic adjustment", "Initial gate", "Reconsidered"],
        [20,42,10,10,12,10,30,70,15,32,12,16,16,30,25,25,12,10,12,12,16,20,28,16])
    pool = sheet("Pool", ["Experiment", "Question", "Pool rank", "Page", "Relevance", "Candidate rank", "Chunk ID",
        "Build", "Run ID"], [20,42,12,10,14,12,30,15,32])
    ablation = sheet("Ablation", ["Experiment", "Test ID", "Strategy", "Backend", "Fusion", "Semantic weight",
        "Top K per route", "Search calls", "Index ms", "Query embedding ms", "Search ms", "Rank before topic",
        "Final rank", "Category", "Expected", "Cited", "Run ID", "Passage scoring ms",
        "Requested K", "Actual K", "Chapter chunks", "Outside initial pool", "Budget rule", "Process MiB"],
        [30,12,13,28,20,16,16,14,14,18,14,17,17,17,14,14,33,20,14,12,14,18,55,15])
    topics = sheet("Knowledge point", ["Experiment", "Test ID", "Topic", "Question", "Decision",
        "Question-only pages", "Final candidates", "Assisted pages", "Extra lookup", "Added page",
        "Resolved question", "Rank bonus", "Run ID"], [26,12,24,50,28,24,24,20,12,12,50,12,28])
    for group, by_case in groups.items():
        latest = list(by_case.values())
        labelled = [r for r in latest if r["expected"] is not None]
        positive = [r for r in labelled if r["expected"]]
        multi = [r for r in positive if len(set(r["expected"])) > 1]
        empty = [r for r in labelled if not r["expected"]]
        if with_routes:
            audited = [r for r in latest if r.get("routes")]
            paths = [r["routes"] for r in audited]
            changes = [(set(r["routes"]["original"]) == set(r["expected"]),
                        set(r["cited"]) == set(r["expected"])) for r in audited if r["expected"] is not None]
            calls = [sum("search_ms" in s for s in p["steps"]) for p in paths]
            add(flow, [group, len(latest), sum(bool(p["steps"]) for p in paths),
                       sum(p["applied"] for p in paths),
                       sum(set(r["routes"]["original"]) != set(r["cited"]) for r in audited),
                       changes.count((False, True)), changes.count((True, False)),
                       sum(n > 0 for n in calls), sum(calls),
                       mean(p.get("elapsed_ms", 0) for p in paths) if paths else None,
                       mean(len(r["pages"]) - r["routes"]["initial_k"] for r in audited) if audited else None,
                       sum(set(r["expected"]) == set(r["cited"]) for r in labelled), len(labelled)])
        rss = [(r.get("experiment") or {}).get("rss_mib") for r in latest]
        rss = [v for v in rss if v is not None]
        add(budgets, [group, mean(len(r["pages"]) for r in latest),
                      mean(len(set(r["pages"])) for r in latest), sum(r["recall"] == 1 for r in positive),
                      len(positive), len(multi), sum(set(r["expected"]) == set(r["cited"]) for r in multi),
                      sum(r["citation_recall"] == 1 for r in multi),
                      mean(bool(set(r["cited"]) - set(r["expected"])) for r in positive) if positive else None,
                      len(empty), mean(bool(r["cited"]) for r in empty) if empty else None,
                      mean(r["retrieval_ms"] for r in latest), mean(r["answer_ms"] for r in latest),
                      median(r["retrieval_ms"] + r["answer_ms"] for r in latest),
                      mean(rss) if rss else None, max(rss, default=None),
                      sum(set(r["expected"]) == set(r["cited"]) for r in labelled), len(labelled),
                      mean(set(r["cited"]) > set(r["expected"]) for r in positive) if positive else None,
                      mean(r["citation_recall"] == 1 for r in multi) if multi else None,
                      mean(set(r["expected"]) == set(r["cited"]) for r in multi) if multi else None])
        for column in (9, 11, 19, 20, 21):
            budgets.cell(budgets.max_row, column).number_format = "0.0%"
        metrics = [mean(r[k] for r in positive) if positive else None for k in
                   ("recall", "reciprocal_rank", "citation_recall", "precision")]
        add(summary, [group, len(latest), len(labelled), len(positive), *metrics,
                      sum(set(r["cited"]) == set(r["expected"]) for r in labelled),
                      mean(r["retrieval_ms"] for r in latest)])
        for category in dict.fromkeys(r.get("sample", {}).get("category") for r in labelled):
            if not category:
                continue
            subset = [r for r in labelled if r.get("sample", {}).get("category") == category]
            pos = [r for r in subset if r["expected"]]
            add(by_type, [group, category, len(subset), sum(set(r["cited"]) == set(r["expected"]) for r in subset),
                          *[mean(r[k] for r in pos) if pos else None for k in
                            ("recall", "reciprocal_rank", "citation_recall", "precision")],
                          mean(r["retrieval_ms"] for r in subset)])
    for key, r in cases.items():
        sample = r.get("sample")
        if sample:
            add(questions, [sample["id"], sample["category"], r["topic"], r["question"], sample["expected_answer"],
                            pages(r["expected"]) if r["expected"] is not None else "", r["chapter"]], 90)
        cells = []
        for by_case in groups.values():
            item = by_case.get(key)
            cells.append(pages(item["cited"]) + " | " + item["diagnosis"] if item else "Not run")
        add(comparison, [r["question"], r["topic"], pages(r["expected"]) if r["expected"] is not None else "",
                         r["chapter"], *cells], 66)
    for r in runs:
        start, end = [r["label"], r["question"]], [r["build"], r["id"]]
        if path := r.get("routes"):
            for step in path["steps"] or [{}]:
                add(route_log, [r["label"], (r.get("sample") or {}).get("id"), r["question"],
                                path["reason"], step.get("kind"), step.get("query"), pages(step.get("pages", [])),
                                step.get("match"), step.get("cosine"), step.get("anchor"), step.get("selected"),
                                step.get("evidence"), pages(path["original"]), pages(r["cited"]),
                                pages(r["expected"]) if r["expected"] is not None else "",
                                path["initial_k"], len(r["pages"]), step.get("search_ms"),
                                step.get("scoring_ms"), r["id"], path.get("retained_context")], 110 if step else 62)
        add(results, [*start, pages(r["expected"]) if r["expected"] is not None else "", pages(r["pages"]),
            pages(r["cited"]), r["diagnosis"], r["recall"], r["reciprocal_rank"], r["citation_recall"],
            r["precision"], r["retrieval_ms"], r["answer_ms"], r["method"], r["answer"], r["topic"],
            r["chapter"], r["backend"], r["fusion"], r["source"], r["status"], r["time"], r["build"],
            r["replay"], r["id"], r["case"], *[r.get("sample", {}).get(k) for k in ("id", "category", "expected_answer")]], 100)
        config = r.get("experiment")
        if config:
            sample = r.get("sample") or {}
            gold = r["expected"] or []
            def first_hit(sequence):
                return next((i for i, p in enumerate(sequence, 1) if p in gold), None)
            add(ablation, [r["label"], sample.get("id"), config["strategy"], r["backend"], r["fusion"],
                config["weight"], config["depth"], config["lookups"], config["build_ms"], config["embedding_ms"],
                r["retrieval_ms"], first_hit(r["topic_audit"]["original"]), first_hit(r["pages"]),
                sample.get("category"), pages(gold), pages(r["cited"]), r["id"], config.get("passage_ms"),
                config.get("requested_k"), len(r["pages"]), config.get("chapter_chunks"),
                config.get("overflow_count"), config.get("budget_reason"), config.get("rss_mib")])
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
                c.get("question_rank"), c.get("topic_match"), c.get("topic_rank_score"), c.get("bm25"), c.get("sparse_rank"), c.get("dense_rank"),
                c.get("rrf_relevance"), c.get("fusion_rank")], 105)
        for d in r.get("decisions", []):
            add(decisions, [*start, r["pages"][d["ref"]-1], d["ref"], d["score"],
                            d["kept"], d["reason"], d["text"], *end, r.get("sample", {}).get("id"),
                            d.get("coverage"), d.get("quality"), ", ".join(d.get("hits", [])),
                            ", ".join(d.get("focus", [])), ", ".join(d.get("gain") or []),
                            d.get("utility"), d.get("order"), d.get("topic_bonus"),
                            d.get("base_score"), d.get("passage_cosine"), d.get("semantic_delta"),
                            d.get("initial_gate"), d.get("recovered")], 110)
        for s in r["sentences"]:
            add(evidence, [*start, r["pages"][s["ref"]-1], s["ref"], s["score"], s["text"], r["method"], *end], 80)
        for i, c in enumerate(r["pool"], 1):
            add(pool, [*start, i, c["page"], c["relevance"], ranks.get(c["chunk_id"]), c["chunk_id"], *end])
    for tab in book:
        tab.auto_filter.ref = tab.dimensions
    guide = sheet("Guide", ["Field", "Interpretation"], [30,90])
    for pair in [
        ("Ablation", "V5-A = BM25, B = BGE cosine, C = original hybrid, D = BM25 + BGE weighted RRF. Rank = first target in candidates, blank if absent. Index and query times are included in search."),
        ("V7", "A–E request 4, 8, 12, 16 or 24 chunks. F requests the whole chapter. G chooses K per question. All use V6-B selection. Process MiB samples Windows resident memory after each run. It includes shared state and caches."),
        ("Candidate budgets", "Multi-page means at least two distinct target pages. Complete counts all required pages cited, allowing extras. Extra page rate counts positive cases citing any non-target page. False citation rate counts empty-target cases with citations. Blank means no denominator or measurement."),
        ("Complete + extra rate", "Fraction of positive cases that cite all required pages plus at least one additional page. An extra page may still provide helpful context. Total ms combines retrieval and answer selection per question."),
        ("V6", "V6 uses V5-D retrieval. R changes rank weights. A adds passage cosine. B also changes eligibility and complementary selection. Reconsidered means admitted to selection, not necessarily kept. Passage scoring is part of Answer ms."),
        ("V8", "A looks up two examples. B pairs original passages. C combines A and B. D also retrieves subquestions independently. E prioritizes paired definitions. Gains and losses compare each case to its own original citations before decomposition."),
        ("V9", "Reviews V8-E citations against page evidence. Route summary still compares to the original V6-B citations. Compare Runs by test ID for V8-E versus V9."),
        ("V10", "Reviews V9 using same-page body text, OCR, mathematical results and local page reranking. Use the joint comparison to isolate the effect on the same PDF index."),
        ("V11", "Reviews V10 citations using independently retrieved clauses, formula inputs and local page evidence. Compare V10 and V11 on the same index."),
        ("Subquestions", "Route pages show branch candidates or the verified page for a page review. Independent match and cosine describe the initial local pick. A blank selected page means that step was not used in the final selection. Check Runs for the full answer."),
        ("V8 candidates", "Candidate pages are a stable union of original and branch chunks, even on fallback. Scores and ranks are local to each route. Mean route ms overlaps search and answer time. Retrieval coverage does not measure factual support."),
        ("Overview & Compare", "Latest run per chapter ID + normalized topic + question, per label and code hash. Runs retains all attempts. Compare identical case sets."),
        ("Expected", "Blank = unlabelled. Dash = no citation expected. All listed pages are required. Exact pages does not assess factual correctness or highlights."),
        ("Metrics", "Means over positive cases only. Recall = fraction of required pages found. RR = reciprocal rank of first expected page, zero if absent. Precision = correct unique pages / cited unique pages, zero if no citation."),
        ("Pool & Candidates", "Initial pool precedes topic additions and V7 overflow. Candidate ranks count chunks, so a page may occur twice. Relevance includes adjustments. Selection score includes diversity penalties."),
        ("Sentences", "V1/V2 use lexical scores. V3 scores whole passages. Search time includes retrieval and topic checks, excluding answer selection. Replays use current retrieval and local answers only."),
        ("Knowledge point", "V4 logs the original and final candidates. A topic lookup may supply an additional chunk. Topic rank score orders chunks. Topic bonus affects eligible passage utility only."),
        ("Decisions", "V3 Score combines weighted term coverage, rank, phrase and quality signals. Utility adds coverage gained at selection. Pick order is blank for rejected passages. V1 has no decision trace.")]:
        add(guide, list(pair))
    stream = BytesIO()
    book.save(stream)
    stream.seek(0)
    return stream
