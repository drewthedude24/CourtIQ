"""The whole chain on a made-up scene: Ann stands left, Ben right, and Ben shoots at the rim."""
import numpy as np

from vision.pickup.pipeline import find_shooter_boxes, name_people, name_shooters, shooters_in_found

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


def test_names_the_shooter_from_one_known_box_per_player():
    found = scene()

    tracks, names = name_people(found, known={"Ann": [0], "Ben": [1]}, cuts=[])

    assert list(names[-2:]) == ["Ann", "Ben"]
    assert name_shooters(names, find_shooter_boxes(found, tracks, [35 / 24], cuts=[])) == ["Ben"]


def test_an_edit_before_the_release_is_not_crossed():
    found = scene()
    tracks, names = name_people(found, known={"Ann": [0], "Ben": [1]}, cuts=[30])

    assert name_shooters(names, find_shooter_boxes(found, tracks, [35 / 24], cuts=[30])) == [None]


def test_a_shot_goes_to_the_name_most_of_the_shooters_boxes_have():
    names = np.array(["Ben", "Ann", "Ben", None], dtype=object)

    assert name_shooters(names, [[0, 1, 2], [3], []]) == ["Ben", None, None]


def test_finds_the_people_by_itself_and_numbers_them_by_their_shots():
    shooters, people = shooters_in_found(scene(), [35 / 24])

    # Ann took no shots, so she is not one of the people. Ben's boxes are the odd rows.
    assert shooters == [1]
    assert list(people) == [1] and set(people[1] % 2) == {1}


def test_not_sure_when_the_shooter_looks_like_nobody_who_stays():
    # 200 frames of Ann and somebody in green come first. Ben plays only the 40 frames of the scene,
    # too few to be one of the people. Matching would call him the one in green, who is away then.
    found, green = scene(), [600, 400, 650, 550]
    for name in ("ball_frame", "wrist_frame", "person_frame"):
        found[name] = found[name] + 200
    found["person"] = np.concatenate([np.array([[*ANN, 0.9], [*green, 0.9]] * 200), found["person"]])
    found["person_frame"] = np.concatenate([np.arange(200).repeat(2), found["person_frame"]])
    found["look"] = np.array([[1.0, 0, 0], [0, 1.0, 0]] * 200 + [[1.0, 0, 0], [0, 0, 1.0]] * FRAMES)
    found["look_person"] = np.arange(480)

    assert shooters_in_found(found, [235 / 24]) == ([None], {})


def test_nobody_in_the_picture_is_not_sure():
    found = scene()
    found["person"], found["person_frame"] = np.zeros((0, 5)), np.zeros(0, int)
    del found["look"], found["look_person"], found["wrist"], found["wrist_frame"]

    assert shooters_in_found(found, [35 / 24]) == ([None], {})
