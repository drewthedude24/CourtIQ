"""The whole chain on a made-up scene: Ann stands left, Ben right, and Ben shoots at the rim."""
import numpy as np

from vision.pickup.pipeline import find_shooters, name_people, shooters_in_found

FRAMES = 40
ANN, BEN = [300, 400, 350, 550], [800, 400, 850, 550]


def scene():
    both = np.arange(FRAMES).repeat(2)
    # Ben holds the ball until frame 20, then it flies to the rim at (500, 100) and gets there on frame 35.
    ball = [(825, 400) if f <= 20 else (825 - 325 * (f - 20) / 15, 400 - 300 * (f - 20) / 15) for f in range(36)]
    ball_boxes = np.array([[x - 15, y - 15, x + 15, y + 15] for x, y in ball])
    return {
        "fps": 24,
        "person": np.array([[*ANN, 0.9], [*BEN, 0.9]] * FRAMES, dtype=float), "person_frame": both,
        "ball": ball_boxes, "ball_frame": np.arange(36),
        "rim": np.array([[470, 100, 530, 160]] * FRAMES, dtype=float),
        "wrist": np.array([[325, 400, *ANN], [825, 400, *BEN]] * FRAMES, dtype=float), "wrist_frame": both,
        "look": np.array([[1.0, 0.0], [0.0, 1.0]] * FRAMES), "look_person": np.arange(2 * FRAMES),
    }


def test_names_the_shooter_from_one_tap_per_player():
    found = scene()

    tracks, names = name_people(found, taps={"Ann": [0], "Ben": [1]}, cuts=[])

    assert list(names[-2:]) == ["Ann", "Ben"]
    assert find_shooters(found, tracks, names, [35 / 24], cuts=[]) == ["Ben"]


def test_an_edit_before_the_release_is_not_crossed():
    found = scene()
    tracks, names = name_people(found, taps={"Ann": [0], "Ben": [1]}, cuts=[30])

    assert find_shooters(found, tracks, names, [35 / 24], cuts=[30]) == [None]


def test_names_the_shooters_from_where_the_user_tapped():
    taps = {"Ann": [(0, 325, 500)], "Ben": [(3, 825, 500)]}

    assert shooters_in_found(scene(), [35 / 24], taps) == ["Ben"]
