"""Pure MCQ aggregation. This does not inspect evidence or call any service."""

def summarize_mcq(entries, *, multiple_answers=False):
    """Use validated per-option verdicts after caller checks schema/citations/conflicts.

    The caller must handle malformed questions and evidence conflicts separately.
    No generator answer or model's overall answer is accepted by this function.
    """
    if not isinstance(entries, list) or not 2 <= len(entries) <= 5:
        raise ValueError("Expected two to five option verdicts.")
    if any(not isinstance(entry, dict) or entry.get("id") not in {"A","B","C","D","E"}
           or entry.get("verdict") not in {"supported","contradicted","undetermined"} for entry in entries):
        raise ValueError("Invalid option ID or verdict.")
    if len({entry["id"] for entry in entries}) != len(entries):
        raise ValueError("Duplicate option IDs.")
    supported = sorted(entry["id"] for entry in entries if entry["verdict"] == "supported")
    unknown = any(entry["verdict"] == "undetermined" for entry in entries)
    if multiple_answers and len(supported) >= 2 and not unknown:
        assessment, answer, issues = "answerable", supported, []
    elif multiple_answers and supported:
        assessment, answer, issues = "insufficient_evidence", None, ["insufficient_evidence"]
    elif len(supported) >= 2:
        assessment, answer, issues = "ambiguous", None, ["multiple_correct_options"]
    elif len(supported) == 1 and not unknown:
        assessment, answer, issues = "answerable", supported[0], []
    elif not supported and not unknown:
        assessment, answer, issues = "invalid", None, ["no_correct_option"]
    else:
        assessment, answer, issues = "insufficient_evidence", None, ["insufficient_evidence"]
    return {"assessment": assessment, "answer": answer, "issues": issues,
            "needs_web_evidence": assessment == "insufficient_evidence"}
