import cv2 as cv
import numpy as np

from vision.pickup.people import best_boxes, find_people, save_body_pictures

RED, GREEN = [1.0, 0.0], [0.0, 1.0]  # made-up looks: two numbers instead of 512


def group(*pieces):
    """find_people() on pieces of track, each given as (look, the frames it is on).
    Returns the people as sorted lists of piece numbers."""
    boxes = sorted((frame, piece, look) for piece, (look, frames) in enumerate(pieces) for frame in frames)
    frames, numbers, looks = (np.array(column) for column in zip(*boxes))
    people = find_people(frames, numbers, np.arange(len(boxes)), looks)
    return sorted(sorted({int(piece) for piece in numbers[rows]}) for rows in people)


def test_pieces_that_look_alike_are_one_person():
    # The tracker lost the red player between frames 9 and 20.
    assert group((RED, range(10)), (GREEN, range(30)), ([0.9, 0.3], range(20, 30))) == [[0, 2], [1]]


def test_two_people_on_the_same_frame_are_never_joined():
    # Two men in the same outfit. Piece 2 comes later and can only be one of them.
    people = group((RED, range(10)), (RED, range(9, 30)), (RED, range(40, 50)))

    assert sorted(piece for person in people for piece in person) == [0, 1, 2]
    assert len(people) == 2 and [0, 1] not in people


def test_somebody_who_is_only_there_briefly_is_left_out():
    # Green is on 5 of 30 frames, less than one in five.
    assert group((RED, range(30)), (GREEN, range(5))) == [[0]]


def test_nobody_is_found_when_nobody_was_followed_long_enough():
    assert group((RED, range(2))) == []


def found(boxes, fps=10):
    """What detect.py saves, for boxes given as (frame, x1, y1, x2, y2). Everyone looks the same."""
    rows = np.array(boxes, dtype=float)
    return {
        "fps": fps, "person_frame": rows[:, 0].astype(int),
        "person": np.column_stack([rows[:, 1:], np.full(len(rows), 0.9)]),
        "look_person": np.arange(len(rows)), "look": np.array([RED] * len(rows)),
    }


def test_pictures_are_clear_boxes_from_different_moments():
    boxes = found([
        (0, 50, 50, 90, 150),      # row 0
        (10, 50, 50, 90, 160),     # row 1, the tallest clear one
        (50, 50, 50, 90, 190),     # row 2, taller, but someone (row 3) is in the way
        (50, 80, 50, 120, 190),
        (60, 0, 50, 40, 199),      # row 4, cut off by the edge of the picture
        (70, 50, 50, 90, 140),     # row 5
    ])

    # Row 0 is only a second before row 1, so it would show the same moment.
    assert best_boxes(boxes, np.array([0, 1, 2, 4, 5]), width=200, height=200) == [1, 5]


def test_pictures_are_cut_from_the_right_frames_of_the_video(tmp_path):
    video = cv.VideoWriter(str(tmp_path / "clip.avi"), cv.VideoWriter_fourcc(*"MJPG"), 10, (200, 200))
    for frame in range(60):  # every frame is a bit brighter than the one before
        video.write(np.full((200, 200, 3), 4 * frame, np.uint8))
    video.release()

    save_body_pictures(tmp_path / "clip.avi", found([(10, 50, 50, 90, 150), (50, 50, 50, 90, 140)]),
                       {1: np.array([0, 1])}, tmp_path)

    pictures = [cv.imread(str(tmp_path / "players" / f"1_{k}.jpg")) for k in range(2)]
    assert [round(picture.mean() / 4) for picture in pictures] == [10, 50]
    assert pictures[0].shape == (112, 45, 3)  # the 40 x 100 box and a small margin
