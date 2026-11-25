"""Immutable snapshots of exactly the evidence sent to generation."""
from typing import Any
from ..quiz_parser import clean_text

def build_generation_evidence(focus, chunks, terms, *, full_context=False, term_filter=None) -> dict[str, Any]:
    """Snapshot the exact knowledge supplied to generation, not its answer."""
    def source(item):
        return {key: item.get(key) for key in (
            "document_id", "source_file", "section", "page", "chunk_id", "knowledge_key"
        )}

    selected = [focus.chunk]
    seen = {clean_text(focus.chunk.get("chunk_id"))}
    for chunk in chunks:
        key = clean_text(chunk.get("chunk_id"))
        if key in seen:
            continue
        selected.append(chunk)
        seen.add(key)
        if not full_context and len(selected) >= 4:
            break
    refs = [{**source(item), "id": f"R{i}", "text": clean_text(item.get("text")) if full_context
             else clean_text(item.get("text"))[:800]} for i, item in enumerate(selected, 1)]
    pairs = []
    for item in (terms if full_context else terms[:12]):
        if (term_filter or (lambda value: bool(clean_text(value))))(item.get("term")):
            pairs.append({**source(item), "id": f"T{len(pairs)+1}",
                          "term": clean_text(item.get("term")), "definition": clean_text(item.get("definition")),
                          "category": item.get("category")})
    return {"version": "1", "references": refs, "term_pairs": pairs,
            "focus": {**source(focus.chunk), "id": "F1", "text": focus.text}}

