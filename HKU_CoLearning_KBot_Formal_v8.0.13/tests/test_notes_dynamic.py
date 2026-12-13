from common.notes_engine import local_notes_answer, select_local_evidence


def select(items):
    trace = {}
    refs = [{"reference_id": i, "page": i} for i in range(1, 4)]
    result = select_local_evidence("Compare alpha and beta", items, refs, trace)
    assert len(trace["decisions"]) == min(3, len(items))
    return [x[2] for x in result]


def test_drop_weak_and_duplicate_pages():
    assert select([(0.7, "Alpha details", 1), (0.69, "alpha details", 2),
                   (0.15, "Beta details", 3)]) == [1]


def test_keep_novel_support_and_skip_repeated_topic():
    assert select([(0.6, "Alpha details", 1), (0.4, "Beta details", 2),
                   (0.32, "Alpha again", 3)]) == [1, 2]


def test_separate_evidence_after_overview():
    assert select([(0.6, "Alpha and beta", 1), (0.4, "Alpha details", 2),
                   (0.39, "Beta details", 3)]) == [1, 2, 3]


def test_label_and_context():
    assert select([(0.6, "Alpha and beta", 1), (0.3, "Beta: details", 2),
                   (0.2, "More details", 2)]) == [1, 2, 2]


def test_abstain_without_evidence():
    assert local_notes_answer("What is beta?", [])["used_reference_ids"] == []
