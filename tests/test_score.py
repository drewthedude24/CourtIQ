from eval.score import count_by_kind, match_shots


def test_pairs_nearby_shots_and_counts_missed_and_false():
    labels = [(10.0, "MAKE"), (30.0, "MISS")]
    detections = [(10.8, "MAKE"), (50.0, "MISS")]

    pairs, missed, false = match_shots(labels, detections)

    assert pairs == [((10.0, "MAKE"), (10.8, "MAKE"))]
    assert missed == [(30.0, "MISS")]
    assert false == [(50.0, "MISS")]


def test_each_detection_is_used_once_and_closest_wins():
    labels = [(10.0, "MAKE"), (11.0, "MISS")]
    detections = [(10.9, "MISS")]

    pairs, missed, false = match_shots(labels, detections)

    # The detection is closer to the 11.0 shot, so the 10.0 shot counts as missed.
    assert pairs == [((11.0, "MISS"), (10.9, "MISS"))]
    assert missed == [(10.0, "MAKE")]
    assert false == []


def test_a_smaller_window_leaves_out_pairs_further_apart():
    labels = [(10.0, "MAKE"), (30.0, "MISS")]
    detections = [(11.0, "MAKE"), (31.1, "MISS")]

    pairs, missed, false = match_shots(labels, detections, window_s=1.0)

    assert pairs == [((10.0, "MAKE"), (11.0, "MAKE"))]
    assert missed == [(30.0, "MISS")]
    assert false == [(31.1, "MISS")]


def test_counts_found_and_right_shots_for_each_kind():
    kinds = {10.0: "layup", 20.0: "layup", 30.0: "jumper"}
    pairs = [((10.0, "MAKE"), (10.2, "MAKE")), ((30.0, "MISS"), (30.1, "MAKE"))]

    counts = count_by_kind(kinds, pairs, missed=[(20.0, "MISS")])

    # [real shots, found, make/miss right]
    assert counts == {"layup": [2, 1, 1], "jumper": [1, 1, 0]}
