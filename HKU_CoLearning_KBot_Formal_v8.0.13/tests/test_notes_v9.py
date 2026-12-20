"""Page decisions must be justified by the question and chapter, never test labels."""
from io import BytesIO

import pytest
from openpyxl import load_workbook

from student_app.notes_pages import review
from student_app.notes_routes import _review_pages
from tests.test_notes_v8 import URL, details, lab, payload


def build(texts, kept=(1,), scores=(0.79, 0.68), topics=()):
    chunks = [dict(chunk_id=str(i), page=i, section="", text=text)
              for i, text in enumerate(texts, 1)]
    decisions = [dict(ref=i, text=t, passage_cosine=c, initial_gate="Eligible", kept=i in kept)
                 for i, (t, c) in enumerate(zip(texts, scores, strict=True), 1)]
    return dict(search=dict(results=chunks, pool=[], topic_audit=dict(terms=topics)),
                routes=dict(applied=False, steps=[]), decisions=decisions, method="test",
                sentences=[d.copy() for d in decisions if d["kept"]])


def source(page, text, key):
    return dict(id=key, page=page, text=text, document_id="doc", chapter_id="ch",
                chapter_label="test", section_label="", source_file="notes", knowledge_key=key)


def test_pages_import_replay_and_export(lab):
    _, client = lab
    assert b'option value="pages"' in client.get("/notes").data
    body = payload("In Example 1.2, what does variance measure about dispersion?", "pages")
    batch = client.post(URL + "/import", json=body).json
    assert batch["count"] == 2 and set(batch["totals"]) == {"V8-E", "V9"}
    runs = {r["experiment"]["strategy"]: r for r in details(client)}
    row = runs["V9"]
    assert row["cited"] == [2] and row["expected"] == [1]
    assert "Hidden answer" not in row["answer"] and "Wrong chapter" not in row["answer"]
    assert row["routes"]["before_review"] == runs["V8-E"]["cited"]
    replay = client.post(URL + "/" + row["id"] + "/replay", json=dict(label="repeat"))
    assert replay.status_code == 200 and details(client)[0]["cited"] == [2]
    book = load_workbook(BytesIO(client.get(URL + "/export.xlsx").data))
    assert book["Runs"].max_row == 4


def test_numbered_answer_appends_new_source_without_moving_references():
    class Client:
        chapter_rows = [source(8, "Example 2.10", "heading"),
                        source(8, "ANS: Entropy measures uncertainty in a distribution.", "answer"),
                        source(9, "Example 2.1. Answer: A different distribution is uniform.", "other")]

    trace = build(["Another example mentions distributions."], scores=[0.69])
    result = dict(citations=[dict(page=1)], answering_source="local")
    updated = _review_pages(Client(), "What uncertainty does entropy measure in Example 2.10?", result, trace)
    assert [c["page"] for c in updated["citations"]] == [8]
    assert updated["citations"][0]["reference_id"] == 2
    assert trace["search"]["results"][0]["chunk_id"] == "1"
    assert trace["sentences"][0]["text"] in updated["citations"][0]["excerpt"]
    assert not trace["decisions"][0]["kept"]


@pytest.mark.parametrize("question", [
    "What does Example 7.1 say about volcanoes?",
    "Which FFT coefficients determine entropy and uncertainty in Example 7.1?",
    "Compare Examples 7.1 and 7.2.",
    "Compare Examples 7.1, 7.2 and 7.3.",
])
def test_unsupported_or_multiple_examples_preserved(question):
    rows = [source(8, "Example 7.1. Answer: Entropy measures uncertainty.", "a")]
    assert review(question, rows, build(["Variance", "Entropy"])) is None


def test_step_not_prefix_or_different_example():
    trace = build(["Output of element 10 = 19", "Output of element 1 = 23"])
    q = "Calculate the first output for Example 6.2."
    assert review(q, [], trace)[1][0].page == 2
    trace["decisions"][1]["text"] = "Example 6.3. Output of element 1 = 23"
    assert review(q, [], trace) is None
    trace = build(["Output of element 1 = 12", "Output of element 1 = 23"])
    assert review(q, [], trace) is None


def test_sequence_requires_exact_input_window_and_answer():
    prompt = "a) Use time-step of 2 to construct input features and output for training."
    rows = [source(4, "Consider 8,5,4,9. " + prompt, "task"), source(5, prompt, "prompt"),
            source(5, "ANS: 8 5 4 and 5 4 9.", "answer")]
    trace = build(["A training task.", "Output features."])
    q = "For 8, 5, 4, 9, give training inputs and targets with a window of two."
    assert [s.key for s in review(q, rows, trace)[1]] == ["prompt", "answer"]
    assert review(q.replace("two", "four"), rows, trace) is None
    assert review(q.replace("8,", "18,"), rows, trace) is None
    assert review(q, rows[:-1], trace) is None


def test_then_requires_new_action_and_common_subject():
    t = build(["Train the classifier.", "Validate the classifier."], scores=(0.79, 0.78))
    q = "How do I train a classifier and then validate it?"
    assert [s.page for s in review(q, [], t)[1]] == [1, 2]
    t["decisions"][1]["text"] = "Validate a signal."
    assert review(q, [], t) is None


def test_weak_extra_page_preserves_comparisons_and_strong_pairs():
    t = build(["Entropy measures uncertainty.", "An incidental mention of a signal."], kept=(1, 2))
    assert review("What is entropy in a signal?", [], t)[1][0].page == 1
    assert review("Compare entropy and signal power.", [], t) is None
    assert review("What is entropy and how does power vary?", [], t) is None
    t["decisions"][1]["passage_cosine"] = 0.78
    assert review("What is entropy in a signal?", [], t) is None


def test_false_split_keeps_original_if_no_extractive_evidence():
    assert review("Define entropy.", [], dict(search=dict(results=[]))) is None
