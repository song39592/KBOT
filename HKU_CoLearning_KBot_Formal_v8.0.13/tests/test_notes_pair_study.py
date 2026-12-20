from scripts.notes_pair_study import Segment, example_index, propose, split_comparison


def test_lookup_number_and_answer_may_be_separate_chunks():
    index = example_index([
        Segment(90, "Example 2.10. Test\nANS: The first result is an estimated quantity."),
        Segment(32, "Example 2.1. Test"),
        Segment(32, "Answer: The second result is a measured quantity."),
        Segment(24, "Example 2.1. No supporting material."),
    ])
    _, _, pair = propose("Which results differ in Examples 2.1 and 2.10?", [], [], index, None)
    assert [s.page for s in pair] == [32, 90]
    assert not propose("Compare Examples 2.1 and 2.2", [], [], index, None)[2]


def test_no_guessing_when_heading_matches_multiple_solutions():
    s = "Example 8.2\nSolution: A valid solution has three distinct roots."
    assert not example_index([Segment(4, s), Segment(6, s)])
    assert not example_index([Segment(4, "Example 8.2\nANS: x=1")])


def test_require_repeated_interleaved_heading_layout():
    one = Segment(3, "E_x_a_m_p_l_e 5.1\nANS: This result has a positive slope.")
    two = Segment(4, "E_x_a_m_p_l_e 5.2\nANS: This result has a negative slope.")
    assert not example_index([one])
    assert set(example_index([one, two])) == {"5.1", "5.2"}


def test_pair_selection_is_optional():
    class Low:
        def passage_scores(self, question, texts):
            return [0.4] * len(texts)
    q = "Contrast performance in TCP and UDP networks."
    left, right = split_comparison(q)
    assert "TCP" in left and "UDP" in right and "networks" in left
    pool = [Segment(11, "TCP networks allow retransmission.", 1),
            Segment(13, "UDP omits acknowledgments.", 2)]
    assert not propose(q, [11], pool, {}, Low())[2]
    assert not propose(q, [], pool, {}, None)[2]
    assert not propose("What is a network?", [11], pool, {}, None)[2]
