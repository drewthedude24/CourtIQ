"""Pick the shooter: the last player with a wrist on the ball before it went to the rim."""
import numpy as np

from vision.pickup.tracks import overlap, rows_by_frame

# A wrist this many ball-widths or less from the ball's centre is on the ball.
ON_BALL = 1.3
# The shooter touches the ball on at least this many frames this close together. A defender's hand
# that only passes the ball does not.
TOUCHES, TOUCH_S = 2, 0.17
# The pose model draws its own box around a person. It is the same person as a tracked box when
# the two overlap this much.
SAME_PERSON = 0.4


def wrists_by_frame(
    wrist_frames: np.ndarray, wrists: np.ndarray, frames: np.ndarray, boxes: np.ndarray, tracks: np.ndarray
) -> dict[int, list[tuple]]:
    """{frame: [(x, y, row of the person's box)]}. Wrists of people without a track are left out.

    wrists: one row each of x, y and the pose model's box around that person.
    """
    people = rows_by_frame(frames, np.flatnonzero(tracks >= 0))
    found = {}
    for frame, rows in rows_by_frame(wrist_frames, np.arange(len(wrists))).items():
        if frame not in people:
            continue
        shared = overlap(wrists[rows, 2:], boxes[people[frame]])
        for (x, y), best, share in zip(wrists[rows, :2], shared.argmax(axis=1), shared.max(axis=1)):
            if share >= SAME_PERSON:
                found.setdefault(frame, []).append((x, y, people[frame][best]))
    return found


def shooter_boxes(path: list[tuple], wrists: dict[int, list[tuple]], tracks: np.ndarray, fps: float) -> list[int]:
    """The rows of the shooter's boxes while they had the ball, oldest first. Empty for "not sure"."""
    touches = []  # (frame, row of the toucher's box), oldest first
    for frame, x, y, width in path:
        distance, row = min(
            ((np.hypot(wrist_x - x, wrist_y - y), row) for wrist_x, wrist_y, row in wrists.get(frame, [])),
            default=(np.inf, None),
        )
        if distance <= ON_BALL * width:
            touches.append((frame, row))

    for last, row in reversed(touches):
        close = [other for frame, other in touches
                 if tracks[other] == tracks[row] and last - TOUCH_S * fps <= frame <= last]
        if len(close) >= TOUCHES:
            return close
    return []
