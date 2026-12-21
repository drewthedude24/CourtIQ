import numpy as np
import pytest

from vision.pickup.players import name_boxes, tapped_boxes

ANN, BEN = [1.0, 0.0], [0.0, 1.0]  # made-up looks: two numbers instead of 512
TAPS = {"Ann": [0], "Ben": [1]}    # the user tapped boxes 0 and 1, both on frame 0


def test_a_piece_gets_the_name_of_the_look_it_matches():
    # Box 2 is a new track that looks like Ben, box 3 one that looks like Ann.
    names = name_boxes(
        frames=np.array([0, 0, 9, 9]), tracks=np.array([1, 2, 3, 4]), pieces=np.array([0, 1, 2, 3]),
        look_rows=np.arange(4), looks=np.array([ANN, BEN, [0.2, 0.9], [0.9, 0.2]]), taps=TAPS,
    )

    assert list(names) == ["Ann", "Ben", "Ben", "Ann"]


def test_two_boxes_on_one_frame_never_get_the_same_name():
    # Both boxes on frame 9 look like Ann. The closer one is Ann, so the other is Ben.
    names = name_boxes(
        frames=np.array([0, 0, 9, 9]), tracks=np.array([1, 2, 3, 4]), pieces=np.array([0, 1, 2, 3]),
        look_rows=np.arange(4), looks=np.array([ANN, BEN, [0.99, 0.1], [0.8, 0.5]]), taps=TAPS,
    )

    assert list(names[2:]) == ["Ann", "Ben"]


def test_an_overlapped_box_takes_the_name_of_the_nearest_piece_of_its_track():
    # One track: Ann, then a pile-up (piece -1, no look), then Ben, because the tracker swapped them.
    names = name_boxes(
        frames=np.array([0, 0, 1, 8, 9]), tracks=np.array([1, 2, 1, 1, 1]), pieces=np.array([0, 1, -1, -1, 2]),
        look_rows=np.array([0, 1, 4]), looks=np.array([ANN, BEN, BEN]), taps=TAPS,
    )

    assert list(names) == ["Ann", "Ben", "Ann", "Ben", "Ben"]


def test_a_box_nobody_can_name_has_no_name():
    # Box 2 has no track. Box 3 has a track, but no look was ever taken of it.
    names = name_boxes(
        frames=np.array([0, 0, 5, 5]), tracks=np.array([1, 2, -1, 3]), pieces=np.array([0, 1, -1, 2]),
        look_rows=np.array([0, 1]), looks=np.array([ANN, BEN]), taps=TAPS,
    )

    assert list(names[2:]) == [None, None]


def test_more_taps_on_a_player_are_averaged():
    # Ann's first tap caught an odd pose that looks more like Ben. Her second tap fixes it.
    looks = np.array([[0.6, 0.8], BEN, ANN, [0.8, 0.6]])
    boxes = dict(frames=np.array([0, 0, 5, 9]), tracks=np.array([1, 2, 3, 4]), pieces=np.array([0, 1, 2, 3]),
                 look_rows=np.arange(4), looks=looks)

    assert name_boxes(**boxes, taps={"Ann": [0, 2], "Ben": [1]})[3] == "Ann"
    assert name_boxes(**boxes, taps={"Ann": [2], "Ben": [0, 1]})[3] == "Ben"


# Frame 7: Ann, Ben partly in front of her, and an unsure box (row 2) that no look was taken of.
# Frame 9: Ben alone.
FOUND = {
    "person_frame": np.array([7, 7, 7, 9]),
    "person": np.array([[100, 100, 300, 500, 0.9], [250, 200, 350, 450, 0.8], [140, 140, 160, 160, 0.1],
                        [600, 200, 700, 450, 0.9]]),
    "look_person": np.array([0, 1, 3]),
}


def test_a_tap_is_the_smallest_box_around_it():
    # The first tap is inside both people. Ben's box is smaller, so he is the one in front.
    assert tapped_boxes(FOUND, {"Ben": [(7, 275, 300)], "Ann": [(7, 120, 300)]}) == {"Ben": [1], "Ann": [0]}


def test_an_unsure_box_without_a_look_does_not_catch_the_tap():
    assert tapped_boxes(FOUND, {"Ann": [(7, 150, 150)]}) == {"Ann": [0]}


def test_a_tap_on_nobody_is_skipped():
    # Ben is at that spot on frame 9, but not on frame 7.
    assert tapped_boxes(FOUND, {"Ben": [(7, 650, 300), (9, 650, 300)]}) == {"Ben": [3]}


def test_a_player_with_no_usable_tap_is_an_error_that_names_them():
    with pytest.raises(ValueError, match="Ben"):
        tapped_boxes(FOUND, {"Ann": [(7, 120, 300)], "Ben": [(7, 900, 300)]})


def test_a_box_tapped_for_two_players_counts_for_neither():
    # Both tapped where they overlap. Ben has another tap, Ann does not.
    with pytest.raises(ValueError, match="Ann"):
        tapped_boxes(FOUND, {"Ann": [(7, 275, 300)], "Ben": [(7, 275, 300), (9, 650, 300)]})
    taps = {"Ann": [(7, 275, 300), (7, 120, 300)], "Ben": [(7, 275, 300), (9, 650, 300)]}
    assert tapped_boxes(FOUND, taps) == {"Ann": [0], "Ben": [3]}
