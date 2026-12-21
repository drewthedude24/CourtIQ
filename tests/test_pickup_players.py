import numpy as np

from vision.pickup.players import name_boxes

ANN, BEN = [1.0, 0.0], [0.0, 1.0]  # made-up looks: two numbers instead of 512
KNOWN = {"Ann": [0], "Ben": [1]}   # boxes 0 and 1, both on frame 0, are known to be them


def test_a_piece_gets_the_name_of_the_look_it_matches():
    # Box 2 is a new track that looks like Ben, box 3 one that looks like Ann.
    names = name_boxes(
        frames=np.array([0, 0, 9, 9]), tracks=np.array([1, 2, 3, 4]), pieces=np.array([0, 1, 2, 3]),
        look_rows=np.arange(4), looks=np.array([ANN, BEN, [0.2, 0.9], [0.9, 0.2]]), known=KNOWN,
    )

    assert list(names) == ["Ann", "Ben", "Ben", "Ann"]


def test_two_boxes_on_one_frame_never_get_the_same_name():
    # Both boxes on frame 9 look like Ann. The closer one is Ann, so the other is Ben.
    names = name_boxes(
        frames=np.array([0, 0, 9, 9]), tracks=np.array([1, 2, 3, 4]), pieces=np.array([0, 1, 2, 3]),
        look_rows=np.arange(4), looks=np.array([ANN, BEN, [0.99, 0.1], [0.8, 0.5]]), known=KNOWN,
    )

    assert list(names[2:]) == ["Ann", "Ben"]


def test_an_overlapped_box_takes_the_name_of_the_nearest_piece_of_its_track():
    # One track: Ann, then a pile-up (piece -1, no look), then Ben, because the tracker swapped them.
    names = name_boxes(
        frames=np.array([0, 0, 1, 8, 9]), tracks=np.array([1, 2, 1, 1, 1]), pieces=np.array([0, 1, -1, -1, 2]),
        look_rows=np.array([0, 1, 4]), looks=np.array([ANN, BEN, BEN]), known=KNOWN,
    )

    assert list(names) == ["Ann", "Ben", "Ann", "Ben", "Ben"]


def test_a_box_nobody_can_name_has_no_name():
    # Box 2 has no track. Box 3 has a track, but no look was ever taken of it.
    names = name_boxes(
        frames=np.array([0, 0, 5, 5]), tracks=np.array([1, 2, -1, 3]), pieces=np.array([0, 1, -1, 2]),
        look_rows=np.array([0, 1]), looks=np.array([ANN, BEN]), known=KNOWN,
    )

    assert list(names[2:]) == [None, None]


def test_all_the_known_boxes_of_a_player_are_averaged():
    # Ann's first box has an odd pose that looks more like Ben. Her second box fixes it.
    looks = np.array([[0.6, 0.8], BEN, ANN, [0.8, 0.6]])
    boxes = dict(frames=np.array([0, 0, 5, 9]), tracks=np.array([1, 2, 3, 4]), pieces=np.array([0, 1, 2, 3]),
                 look_rows=np.arange(4), looks=looks)

    assert name_boxes(**boxes, known={"Ann": [0, 2], "Ben": [1]})[3] == "Ann"
    assert name_boxes(**boxes, known={"Ann": [2], "Ben": [0, 1]})[3] == "Ben"
