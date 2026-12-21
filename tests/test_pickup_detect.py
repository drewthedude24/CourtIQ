import numpy as np

from vision.pickup.detect import GROW, near_shots, wrists_in_crop
from vision.pickup.people import grow


def test_frames_near_a_shot_run_from_two_seconds_before_to_half_a_second_after():
    # At 10 frames a second, a shot at 5 s looks at frames 30 to 55.
    assert near_shots([5.0], fps=10) == set(range(30, 56))


def test_a_shot_near_the_start_does_not_ask_for_frames_before_the_video():
    assert near_shots([1.0], fps=10) == set(range(0, 16))


def test_the_crop_is_the_box_grown_by_15_percent_on_each_side():
    # A 100 x 200 box grows 15 px left and right, 30 px up and down.
    assert grow(np.array([100, 100, 200, 300]), GROW, width=1000, height=1000) == (85, 70, 215, 330)


def test_the_crop_stays_inside_the_picture():
    assert grow(np.array([0, 10, 100, 210]), GROW, width=110, height=220) == (0, 0, 110, 220)


def test_wrists_are_moved_back_to_the_whole_picture_and_keep_the_person_box():
    box = np.array([100, 100, 200, 300])
    pose_boxes = np.array([[15, 30, 115, 230]])  # the person, in crop pixels (crop starts at 85, 70)
    joints = np.zeros((1, 17, 3))
    joints[0, 9] = [20, 50, 0.9]   # left wrist
    joints[0, 10] = [90, 60, 0.9]  # right wrist

    rows = wrists_in_crop(pose_boxes, joints, box, 85, 70)

    assert rows.tolist() == [[105, 120, 100, 100, 200, 300], [175, 130, 100, 100, 200, 300]]


def test_only_the_person_the_crop_was_cut_around_gives_wrists():
    box = np.array([100, 100, 200, 300])
    pose_boxes = np.array([[0, 0, 30, 60], [15, 30, 115, 230]])  # a neighbour's arm, then the person
    joints = np.zeros((2, 17, 3))
    joints[0, 9] = [5, 5, 0.9]
    joints[1, 9] = [20, 50, 0.9]

    rows = wrists_in_crop(pose_boxes, joints, box, 85, 70)

    assert rows[:, :2].tolist() == [[105, 120]]


def test_unsure_wrists_and_empty_crops_give_no_rows():
    joints = np.zeros((1, 17, 3))
    joints[0, 9] = [20, 50, 0.2]

    assert wrists_in_crop(np.array([[0, 0, 100, 200]]), joints, np.array([0, 0, 100, 200]), 0, 0).shape == (0, 6)
    assert wrists_in_crop(np.zeros((0, 4)), np.zeros((0, 17, 3)), np.array([0, 0, 1, 1]), 0, 0).shape == (0, 6)
