"""Shared Notes retrieval, independent of the student session and lab database."""
from time import perf_counter

from common.notes_engine import answer_notes
from common.notes_topic import retrieve_notes
from student_app.notes_experiment import Experiment
from student_app.notes_routes import decompose


def retrieve_answer(client, question, chapter, topic, trace, *, router=None, user_id=""):
    strategy = isinstance(client, Experiment)
    if strategy:
        client.calls.clear()
        if client.reranker:
            client.reranker.elapsed = 0
    start = perf_counter()
    search, effective = retrieve_notes(client, question, chapter, topic)
    if strategy:
        client.finalize_candidates(search, effective)
    retrieved = perf_counter()
    source = search["topic_audit"]["source"]
    result = answer_notes(effective, search.get("results", []), router, user_id,
                          trace=trace, local_context=router is None or source in {"topic", "clarify"},
                          needs_context=source == "clarify", reranker=getattr(client, "reranker", None))
    trace["method"] = "V4 topic assistance / " + trace.get("method", result["answering_source"])
    trace.update(search=search, retrieval_ms=round((retrieved-start)*1000, 2),
                 answer_ms=round((perf_counter()-retrieved)*1000, 2))
    if strategy:
        if client.decompose:
            result = decompose(client, chapter, result, trace, topic=topic)
        trace["experiment"] = client.audit()
        if client.strategy != "V4":
            trace["method"] = client.strategy + " / " + trace["method"]
    return result


def v9_evidence(repository, encoder, question, chapter, topic, trace, *, strategy="V9"):
    # A request owns its rankings, chapter rows and reranker. Only the locked
    # embedding cache is shared. Never ask an LLM to choose the pages.
    client = Experiment(repository, encoder, strategy)
    result = retrieve_answer(client, question, chapter, topic, trace)
    return result, trace["search"]["topic_audit"]["source"]
