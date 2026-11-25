import copy
import pytest
from common.question_verification.aggregation import summarize_mcq

@pytest.mark.parametrize("verdicts,assessment,answer,needs_web", [
    (["supported","contradicted","contradicted","contradicted"],"answerable","A",False),
    (["supported","undetermined","contradicted","contradicted"],"insufficient_evidence",None,True),
    (["supported","supported","undetermined","contradicted"],"ambiguous",None,False),
    (["contradicted"]*4,"invalid",None,False),
    (["undetermined"]*4,"insufficient_evidence",None,True),
])
def test_summary_and_web_need_follow_option_evidence(verdicts,assessment,answer,needs_web):
    entries=[{"id":chr(65+i),"verdict":v} for i,v in enumerate(verdicts)]
    original=copy.deepcopy(entries)
    result=summarize_mcq(entries)
    assert (result["assessment"],result["answer"],result["needs_web_evidence"]) == (assessment,answer,needs_web)
    assert result["issues"] == {"answerable":[],"ambiguous":["multiple_correct_options"],"invalid":["no_correct_option"],"insufficient_evidence":["insufficient_evidence"]}[assessment]
    assert entries==original

@pytest.mark.parametrize("entries", [[],[{"id":"A","verdict":"supported"},{"id":"A","verdict":"contradicted"}],
                                      [{"id":"A","verdict":"guess"},{"id":"B","verdict":"supported"}]])
def test_invalid_verdict_collections_are_rejected(entries):
    with pytest.raises(ValueError):
        summarize_mcq(entries)
