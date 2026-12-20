"""Notes retrieval strategies shared by Knowledge Service V9 and the local lab."""
from collections import Counter
from copy import copy
from hashlib import sha256
from math import log1p
from threading import RLock
from time import perf_counter

from common.embedding_utils import load_local_sentence_transformer, semantic_query_text
from knowledge_service.chroma_index import chunk_embedding_text
from knowledge_service.retrieval import tokens, diverse_rank
from student_app.notes_rerank import EvidenceReranker
from student_app.notes_budget import BUDGETS, apply_budget, working_set_mib

STRATEGIES = ("V4", "V5-A", "V5-B", "V5-C", "V5-D")
EVIDENCE_TRIAL = ("V5-D", "V6-R", "V6-A", "V6-B")
ROUTE_TRIAL = ("V6-B", "V8-A", "V8-B", "V8-C", "V8-D", "V8-E")
PAGE_TRIAL = ("V8-E", "V9")
JOINT_TRIAL = ("V9", "V10")
REVIEW_TRIAL = ("V10", "V11")


class ExperimentError(RuntimeError):
    """Never let the optional topic fallback silently swallow a failed experiment."""


def bm25(query, corpus, k1=1.5, b=0.75):
    """BM25 with positive IDF. The collection is all chunks in the selected chapter."""
    n = len(corpus)
    average = sum(sum(row.values()) for row in corpus) / max(n, 1) or 1
    scores = [0.0] * n
    for word in sorted(set(tokens(query))):
        df = sum(word in row for row in corpus)
        idf = log1p((n - df + 0.5) / (df + 0.5))
        for i, row in enumerate(corpus):
            if tf := row[word]:
                norm = 1 - b + b * sum(row.values()) / average
                scores[i] += idf * tf * (k1 + 1) / (tf + k1 * norm)
    return scores


def ranks(scores, depth):
    order = sorted((i for i, v in enumerate(scores) if v > 0), key=lambda i: -scores[i])
    return {i: rank for rank, i in enumerate(order[:depth], 1)}


def reciprocal(rank):
    return 61 / (60 + rank) if rank else 0.0


class ExactBGE:
    """Exact cosine over a single cached chapter. Never downloads model files."""
    def __init__(self, path):
        self.path = path
        self.lock = RLock()
        self.signature = self.vectors = self.model = None
        self.passage_cache = {}

    def encode(self, texts):
        if self.model is None:
            self.model = load_local_sentence_transformer(self.path)
            if self.model is None:
                raise ExperimentError("Cannot load local BGE. Check the model files and V5 dependencies.")
        return self.model.encode(texts, batch_size=8, normalize_embeddings=True,
                                 convert_to_numpy=True, show_progress_bar=False)

    def passage_scores(self, question, texts):
        # Separate cache: these are exact display passages, without chunk headings.
        with self.lock:
            try:
                unseen = list(dict.fromkeys(t for t in texts if t not in self.passage_cache))
                vectors = self.encode([semantic_query_text(question, self.path), *unseen])
                self.passage_cache.update((t, v.copy()) for t, v in zip(unseen, vectors[1:], strict=True))
                scores = [float(self.passage_cache[t] @ vectors[0]) for t in texts]
                while len(self.passage_cache) > 512:
                    self.passage_cache.pop(next(iter(self.passage_cache)))
                return scores
            except ExperimentError:
                raise
            except Exception as exc:
                raise ExperimentError("BGE passage scoring failed. No fallback was used.") from exc

    def similarities(self, rows, question):
        with self.lock:
            try:
                start = perf_counter()
                texts = [chunk_embedding_text(r) for r in rows]
                signature = sha256(repr(texts).encode()).hexdigest()
                if self.signature != signature:
                    self.vectors = self.encode(texts)
                    self.signature = signature
                ready = perf_counter()
                query = self.encode([semantic_query_text(question, self.path)])[0]
                scores = (self.vectors @ query).tolist()
                return scores, (ready-start)*1000, (perf_counter()-ready)*1000
            except ExperimentError:
                raise
            except Exception as exc:
                raise ExperimentError("BGE inference failed. No lexical fallback was used.") from exc


class Experiment:
    """Per-request client. Never mutate the shared knowledge repository or global settings."""
    def __init__(self, repo, encoder, strategy, weight=0.5, depth=20):
        if strategy not in (*STRATEGIES, *EVIDENCE_TRIAL, *BUDGETS, *ROUTE_TRIAL, *PAGE_TRIAL, *REVIEW_TRIAL) or not 0 < weight < 1 or not 16 <= depth <= 100:
            raise ExperimentError("Check strategy, semantic weight (0–1 exclusive) and depth (16–100).")
        self.repo = copy(repo)
        self.strategy, self.encoder = strategy, encoder
        self.retrieval = "V5-D" if strategy in (*EVIDENCE_TRIAL, *BUDGETS, *ROUTE_TRIAL, *PAGE_TRIAL, *REVIEW_TRIAL) else strategy
        self.budget_info = {}
        self.decompose = strategy in (*PAGE_TRIAL, *REVIEW_TRIAL) or strategy.startswith("V8-")
        self.reranker = (EvidenceReranker(encoder, expand=self.decompose or strategy == "V6-B" or strategy in BUDGETS,
                                           semantic=strategy != "V6-R")
                         if strategy.startswith("V6-") or self.decompose or strategy in BUDGETS else None)
        self.repo.semantic_index = LegacyAdapter(self) if strategy == "V5-C" else None
        self.weight, self.depth = weight, depth
        self.calls = []

    def dense(self, rows, query):
        scores, build, query_ms = self.encoder.similarities(rows, query)
        self.calls[-1].update(build_ms=round(build, 3), embedding_ms=round(query_ms, 3))
        return scores

    def search(self, query, chapter, limit, used):
        if not chapter:
            raise ExperimentError("A chapter must be selected.")
        self.calls.append(dict(build_ms=0, embedding_ms=0))
        if self.strategy in ("V4", "V5-C"):
            result = self.repo.search(query, limit, chapter, used, trace_pool=True)
            if self.strategy == "V5-C" and result["retrieval_fusion"] != "weighted-rrf":
                raise ExperimentError("Original hybrid search had no semantic candidates.")
        else:
            result = self.rank(query, chapter, limit, used)
        positions = {row["chunk_id"]: i for i, row in enumerate(result.get("pool", []), 1)}
        for chunk in result["results"]:
            chunk["fusion_rank"] = positions.get(chunk["chunk_id"])
        return result

    def rank(self, query, chapter, limit, used):
        with self.repo._connect() as db:
            rows = db.execute("""SELECT c.*, d.filename source_file FROM chunks c
                JOIN documents d ON c.document_id=d.id WHERE c.chapter_id=? ORDER BY c.position""",
                              (chapter,)).fetchall()
        if not rows:
            raise ExperimentError("No indexed text in this chapter.")
        if self.decompose and len(self.calls) == 1:
            self.chapter_rows = rows
        sparse = dense = []
        if self.strategy != "V5-B":
            corpus = [Counter(tokens(" ".join(r[k] for k in ("chapter_label", "section_label", "text"))))
                      for r in rows]
            sparse = bm25(query, corpus)
        if self.strategy != "V5-A":
            dense = self.dense(rows, query)
        sr, dr = ranks(sparse, self.depth), ranks(dense, self.depth)
        members = sr.keys() | dr.keys()
        indices = sorted(members)
        overflow = []
        if self.strategy in BUDGETS:
            indices = range(len(rows))
            full_sparse, full_dense = ranks(sparse, len(rows)), ranks(dense, len(rows))
        peak = max(sparse, default=0) or 1
        pool = []
        for i in indices:
            row = rows[i]
            tail = i not in members
            s, d = (full_sparse.get(i), full_dense.get(i)) if tail else (sr.get(i), dr.get(i))
            lexical = sparse[i] / peak if sparse else None
            semantic = dense[i] if dense else None
            rrf = None
            if self.retrieval == "V5-D":
                rrf = (1-self.weight)*reciprocal(s) + self.weight*reciprocal(d)
                score = rrf
            else:
                score = lexical if sparse else semantic
            destination = overflow if tail else pool
            destination.append(dict(chunk_id=row["id"], page=row["page"], document_id=row["document_id"],
                             source_file=row["source_file"], chapter_id=chapter, chapter=row["chapter_label"],
                             section=row["section_label"], knowledge_key=row["knowledge_key"], text=row["text"],
                             bm25=sparse[i] if sparse else None, sparse_rank=s, dense_rank=d,
                             lexical_relevance=lexical, semantic_relevance=semantic, rrf_relevance=rrf,
                             relevance=score))
        pool.sort(key=lambda c: -c["relevance"])
        chosen, exhausted = diverse_rank(pool, limit, used)
        result = dict(results=chosen, candidate_count=len(pool), coverage_exhausted=exhausted,
                    retrieval_backend="bm25" if not dense else "bge-base-en-v1.5 / exact cosine",
                    retrieval_fusion={"V5-A": "bm25", "V5-B": "cosine", "V5-D": "bm25-bge-rrf"}[self.retrieval],
                    pool=[{k: c[k] for k in ("chunk_id", "page", "relevance")} for c in pool])
        if self.strategy in BUDGETS:
            overflow.sort(key=lambda c: -c["relevance"])
            for rank, chunk in enumerate(pool + overflow, 1):
                chunk["fusion_rank"] = rank
            result["_budget_pool"] = (pool, overflow)
        return result

    def finalize_candidates(self, search, question):
        if self.strategy in BUDGETS:
            self.budget_info = apply_budget(search, self.strategy, question)

    def audit(self):
        return dict(strategy=self.strategy, depth=self.depth if self.retrieval in ("V5-A", "V5-B", "V5-D") else None,
                    weight={"V5-C": self.repo.dense_weight, "V5-D": self.weight}.get(self.retrieval),
                    passage_ms=self.reranker.elapsed if self.reranker else None,
                    build_ms=sum(c["build_ms"] for c in self.calls),
                    embedding_ms=sum(c["embedding_ms"] for c in self.calls), lookups=len(self.calls),
                    rss_mib=working_set_mib() if self.budget_info or self.decompose or self.strategy == "V6-B" else None,
                    **self.budget_info)


class LegacyAdapter:
    """Use the repository's original fusion and cutoffs with the same BGE as B/D."""
    def __init__(self, experiment):
        self.experiment = experiment

    def backend_name(self, fallback):
        return "legacy / BGE exact cosine"

    def search(self, rows, query, *, top_k, chapter_id):
        if not rows:
            raise ExperimentError("No indexed text in this chapter.")
        scores = self.experiment.dense(rows, query)
        return {rows[i]["id"]: scores[i] for i in ranks(scores, top_k)}
