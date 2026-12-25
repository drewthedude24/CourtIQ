"""Link person boxes into tracks, then cut the tracks where they can't be trusted.

A track is one person's boxes from frame to frame. Trackers mix people up when they cross, so a
track is cut into pieces wherever its box overlaps someone else's. Each piece is one person.
"""
from collections.abc import Sequence
from types import SimpleNamespace

import numpy as np
from ultralytics.engine.results import Boxes
from ultralytics.trackers.byte_tracker import BYTETracker

# Boxes sharing more than this much of their area (0 to 1) count as a pile-up.
OVERLAP = 0.3
# Only a box this sure can start a track. Less sure ones can still continue one.
SURE = 0.5
TRACKER = SimpleNamespace(
    track_high_thresh=SURE, new_track_thresh=SURE, track_low_thresh=0.1,
    track_buffer=24,  # frames a lost person is remembered for
    match_thresh=0.8, fuse_score=True,
)


def link(frames: np.ndarray, boxes: np.ndarray, confidence: np.ndarray, cuts: Sequence[int]) -> np.ndarray:
    """The track number of every box, or -1. `frames` must be in order.

    cuts: frames where the video jumps because it was edited. Every track ends there.
    """
    tracks = np.full(len(frames), -1)
    tracker, used = BYTETracker(TRACKER), 0
    for frame in range(frames[0], frames[-1] + 1):
        if frame in cuts:
            tracker, used = BYTETracker(TRACKER), tracks.max() + 1  # it numbers from 1 again
        start, end = np.searchsorted(frames, [frame, frame + 1])
        rows = np.column_stack([boxes[start:end], confidence[start:end], np.zeros(end - start)])
        # The tracker only uses the picture size to clip boxes, and these are inside already.
        tracked = tracker.update(Boxes(rows.astype(np.float32), orig_shape=(1, 1)))
        if len(tracked):
            # Columns: the box (4), track number, confidence, class, row of the box it came from.
            tracks[start + tracked[:, -1].astype(int)] = used + tracked[:, 4]
    return tracks


def cut_at_overlaps(frames: np.ndarray, boxes: np.ndarray, tracks: np.ndarray) -> np.ndarray:
    """The piece number of every box, or -1 if it has no track or overlaps someone."""
    alone = tracks >= 0
    for rows in rows_by_frame(frames, np.flatnonzero(alone)).values():
        shared = overlap(boxes[rows], boxes[rows])
        np.fill_diagonal(shared, 0)
        alone[rows] = shared.max(axis=1) < OVERLAP

    pieces = np.full(len(frames), -1)
    rows = np.flatnonzero(alone)
    rows = rows[np.lexsort((frames[rows], tracks[rows]))]  # track by track, in time order
    # A new piece starts with a new track, or when the track skipped a frame.
    starts = (np.diff(tracks[rows], prepend=-1) != 0) | (np.diff(frames[rows], prepend=-1) != 1)
    pieces[rows] = np.cumsum(starts) - 1
    return pieces


def rows_by_frame(frames: np.ndarray, rows: np.ndarray) -> dict[int, np.ndarray]:
    """{frame: array of the given rows that are on it}. The rows must be in frame order."""
    if len(rows) == 0:
        return {}
    starts = np.flatnonzero(np.diff(frames[rows])) + 1
    return {int(frames[group[0]]): group for group in np.split(rows, starts)}


def overlap(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """How much every box in `a` overlaps every box in `b`: shared area / total area (IoU)."""
    left_top = np.maximum(a[:, None, :2], b[None, :, :2])
    right_bottom = np.minimum(a[:, None, 2:], b[None, :, 2:])
    shared = np.clip(right_bottom - left_top, 0, None).prod(axis=2)
    return shared / (area(a)[:, None] + area(b)[None, :] - shared)


def area(boxes):
    return (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
