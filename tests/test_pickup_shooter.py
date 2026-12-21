import numpy as np

from vision.pickup.shooter import shooter_boxes, wrists_by_frame

FPS = 24
# Boxes 0-9 are Ann's track on frames 0-9, boxes 10-19 are Ben's.
TRACKS = np.repeat([1, 2], 10)
PATH = [(f, 100, 200 - 20 * f, 30) for f in range(10)]  # the ball goes up from y = 200


def touching(person, frames):
    """Wrists that are on the ball on these frames."""
    return {f: [(100, 200 - 20 * f, person * 10 + f)] for f in frames}


def test_the_last_player_with_a_wrist_on_the_ball_is_the_shooter():
    wrists = {**touching(0, [0, 1, 2]), **touching(1, [4, 5, 6])}

    assert shooter_boxes(PATH, wrists, TRACKS, FPS) == [14, 15, 16]


def test_one_touch_is_not_enough():
    # Ben's hand passes the ball once, like a defender reaching at the shot.
    wrists = {**touching(0, [0, 1, 2]), **touching(1, [6])}

    assert shooter_boxes(PATH, wrists, TRACKS, FPS) == [0, 1, 2]


def test_the_closest_wrist_is_the_one_on_the_ball():
    wrists = {f: [(130, 200 - 20 * f, f), (105, 200 - 20 * f, 10 + f)] for f in range(3)}

    assert shooter_boxes(PATH, wrists, TRACKS, FPS) == [10, 11, 12]


def test_not_sure_when_nobody_touched_the_ball():
    wrists = {f: [(300, 200, f)] for f in range(10)}

    assert shooter_boxes(PATH, wrists, TRACKS, FPS) == []


def test_not_sure_without_a_ball_path():
    assert shooter_boxes([], touching(0, [0, 1, 2]), TRACKS, FPS) == []


def test_wrists_go_to_the_tracked_person_whose_box_matches():
    frames = np.array([5, 5, 5])
    boxes = np.array([[0, 0, 50, 150], [200, 0, 250, 150], [400, 0, 450, 150]], dtype=float)
    tracks = np.array([1, 2, -1])
    wrists = np.array([
        [210, 40, 202, 0, 252, 150],  # on the second person's box
        [410, 40, 400, 0, 450, 150],  # the third person has no track
        [700, 40, 700, 0, 750, 150],  # nobody there
    ], dtype=float)

    assert wrists_by_frame(np.array([5, 5, 5]), wrists, frames, boxes, tracks) == {5: [(210, 40, 1)]}
