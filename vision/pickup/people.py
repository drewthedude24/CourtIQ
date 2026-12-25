"""Find the people who play in a video from their clothes, and cut out pictures of them.

A look is the list of numbers a model gives for a picture of a person (see detect.py). The pieces of
track that look alike are joined into one person. Nobody has to say who is who, or how many there are.
"""
import shutil
from collections.abc import Collection, Iterator
from pathlib import Path

import cv2 as cv
import numpy as np

from vision.pickup.players import unit
from vision.pickup.tracks import overlap

# A piece of track with fewer looks than this is too short to go by.
MIN_LOOKS = 3
# Pieces are joined while the two most alike groups are at least this much alike (1 = the same).
SAME_PERSON = 0.70
# A person is on at least this share of the frames that looks were taken on. Others are passers-by.
MIN_SHARE = 0.2
# A shot counts for a person only if the shooter looked at least this much like them around the shot,
# this many seconds before and after it.
MIN_LIKE, AROUND_SHOT_S = 0.6, 2.6

# Pictures: how many per person, how many seconds apart, and how sure the box must be.
PICTURES, APART_S, SURE = 3, 3, 0.7
# In a clear picture nobody else's box overlaps more than this, and the box stays this many pixels
# inside the frame.
CLEAR, EDGE = 0.02, 5
MARGIN = 0.06  # added on every side of the box, as a share of its size


def find_people(
    frames: np.ndarray, pieces: np.ndarray, look_rows: np.ndarray, looks: np.ndarray
) -> list[np.ndarray]:
    """One array of box rows per person: the boxes with a look that show them.

    frames, pieces: the frame and the piece of track of every box. look_rows: which box each look is of.
    """
    looks, look_frames = unit(looks), np.unique(frames[look_rows], return_inverse=True)[1]
    look_pieces = pieces[look_rows]
    # Every group starts as one piece. A group is a list of positions in `looks`.
    groups = [np.flatnonzero(look_pieces == piece) for piece in np.unique(look_pieces[look_pieces >= 0])]
    groups = [group for group in groups if len(group) >= MIN_LOOKS]
    if not groups:
        return []

    average = unit(np.array([looks[group].sum(axis=0) for group in groups]))
    alike = average @ average.T
    # Two groups on the same frame are two people, whatever they wear. Minus infinity stays minus
    # infinity in every average below, so they are never joined later either.
    seen = np.zeros((len(groups), look_frames.max() + 1), np.float32)
    for number, group in enumerate(groups):
        seen[number, look_frames[group]] = 1
    alike[seen @ seen.T > 0] = -np.inf  # this includes every group with itself

    while True:
        a, b = np.unravel_index(alike.argmax(), alike.shape)
        if alike[a, b] < SAME_PERSON:
            break
        # The joined group is as like another group as its two halves were on average.
        size_a, size_b = len(groups[a]), len(groups[b])
        alike[a] = alike[:, a] = (alike[a] * size_a + alike[b] * size_b) / (size_a + size_b)
        alike[b] = alike[:, b] = -np.inf
        groups[a], groups[b] = np.concatenate([groups[a], groups[b]]), groups[b][:0]

    least = MIN_SHARE * (look_frames.max() + 1)
    return [look_rows[group] for group in groups if len(np.unique(look_frames[group])) >= least]


def is_like(found: dict, tracks: np.ndarray, pieces: np.ndarray, shooter_box: int, person: np.ndarray) -> bool:
    """Whether the shooter looked like this person around the shot.

    Matching gives every box the best name that is left, so somebody who only played for a while
    can get another person's name. This catches some of those.
    shooter_box: the row of the box that had the ball. person: the rows find_people gave.
    """
    frames, look_rows, looks = found["person_frame"], found["look_person"], found["look"]
    near = np.abs(frames[look_rows] - frames[shooter_box]) <= AROUND_SHOT_S * found["fps"]
    mine = near & (tracks[look_rows] == tracks[shooter_box]) & (pieces[look_rows] >= 0)
    if not mine.any():
        return False
    shooter, average = unit(np.array([
        unit(looks[mine]).mean(axis=0), unit(looks[np.searchsorted(look_rows, person)]).mean(axis=0)]))
    return shooter @ average >= MIN_LIKE


def save_body_pictures(
    video_path: str | Path, found: dict, people: dict[int, np.ndarray], output_directory: Path
) -> None:
    """Save up to PICTURES pictures of everyone as <output_directory>/players/<number>_<0, 1 or 2>.jpg.

    people: {number: the rows find_people gave}.
    """
    folder = output_directory / "players"
    shutil.rmtree(folder, ignore_errors=True)  # left over from a try that failed
    folder.mkdir()
    video = cv.VideoCapture(str(video_path))
    width, height = video.get(cv.CAP_PROP_FRAME_WIDTH), video.get(cv.CAP_PROP_FRAME_HEIGHT)
    video.release()

    wanted = {}  # frame -> [(file name, box)]
    for number, rows in people.items():
        for k, row in enumerate(best_boxes(found, rows, width, height)):
            wanted.setdefault(int(found["person_frame"][row]), []).append(
                (f"{number}_{k}.jpg", found["person"][row, :4]))
    for frame, picture in frames_at(video_path, wanted):
        for name, box in wanted[frame]:
            x0, y0, x1, y1 = grow(box, MARGIN, width, height)
            cv.imwrite(str(folder / name), picture[y0:y1, x0:x1], [cv.IMWRITE_JPEG_QUALITY, 85])


def best_boxes(found, rows, width, height):
    """The rows of up to PICTURES boxes that show a person best, the best one first: sure, clear of
    other people and of the frame's edge, and typical of how they look. Of those, the tallest."""
    frames, boxes = found["person_frame"], found["person"][:, :4]
    looks = unit(found["look"][np.searchsorted(found["look_person"], rows)])
    likeness = looks @ looks.mean(axis=0)
    typical = likeness >= np.median(likeness)
    left, top, right, bottom = boxes[rows].T
    inside = (left > EDGE) & (top > EDGE) & (right < width - EDGE) & (bottom < height - EDGE)
    # The box always overlaps itself, so 1 means nobody else.
    clear = np.array([(overlap(boxes[[row]], boxes[frames == frames[row]]) > CLEAR).sum() == 1 for row in rows])
    good = typical & inside & clear & (found["person"][rows, 4] >= SURE)
    candidates = rows[good if good.any() else typical]

    best = []
    for row in candidates[np.argsort(boxes[candidates, 1] - boxes[candidates, 3])]:  # tallest first
        if all(abs(frames[row] - frames[other]) > APART_S * found["fps"] for other in best):
            best.append(int(row))
    return best[:PICTURES]


def frames_at(video_path: str | Path, wanted: Collection[int]) -> Iterator[tuple[int, np.ndarray]]:
    """(frame number, picture) of every wanted frame, in order. It counts frames from the start,
    because jumping to one can land on a neighbour when a video's frames are unevenly spaced."""
    video = cv.VideoCapture(str(video_path))
    for frame in range(max(wanted, default=-1) + 1):
        if frame not in wanted:
            if not video.grab():  # moves past the frame without turning it into a picture
                break
            continue
        read, picture = video.read()
        if not read:
            break
        yield frame, picture


def grow(box: np.ndarray, share: float, width: float, height: float) -> tuple[int, int, int, int]:
    """The box grown by this share of its size on every side, kept inside the picture: x0, y0, x1, y1."""
    grow_x, grow_y = share * (box[2] - box[0]), share * (box[3] - box[1])
    return (int(max(0, box[0] - grow_x)), int(max(0, box[1] - grow_y)),
            int(min(width, box[2] + grow_x)), int(min(height, box[3] + grow_y)))
