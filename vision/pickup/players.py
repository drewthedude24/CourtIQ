"""Name every person box, from boxes that are known to show each player.

A look is the list of numbers a model gives for a picture of a person (see detect.py).
Each piece of track gets the average look of its boxes. On every frame, the pieces that are there
are matched to the players all at once, so two boxes never get the same name. A piece keeps the
name it was given most often.
"""
import lap
import numpy as np

from vision.pickup.tracks import rows_by_frame


def name_boxes(
    frames: np.ndarray, tracks: np.ndarray, pieces: np.ndarray,
    look_rows: np.ndarray, looks: np.ndarray, known: dict,
) -> np.ndarray:
    """The player's name for every box, or None.

    look_rows: which box each look was taken of, in order.
    known: {player: rows of boxes that show them}. A look must have been taken of each.
    """
    players = np.array([*known, None], dtype=object)  # the last one, number -1, is "no name"
    looks = unit(looks)
    players_looks = unit(np.array([looks[np.searchsorted(look_rows, boxes)].mean(axis=0) for boxes in known.values()]))

    # The average look of each piece, and how much it is like each player.
    look_pieces = pieces[look_rows]
    usable = look_pieces >= 0
    total = np.zeros((pieces.max() + 1, looks.shape[1]))
    np.add.at(total, look_pieces[usable], looks[usable])
    likeness = unit(total) @ players_looks.T

    votes = np.zeros(likeness.shape)
    for rows in rows_by_frame(frames, look_rows[usable]).values():
        here = pieces[rows]
        # lapjv pairs pieces with players so the total cost is lowest. -1 means left over.
        _, player, _ = lap.lapjv(1 - likeness[here], extend_cost=True)
        votes[here[player >= 0], player[player >= 0]] += 1
    piece_player = np.where(votes.any(axis=1), votes.argmax(axis=1), -1)

    numbers = np.where(pieces >= 0, piece_player[pieces], -1)
    for track in np.unique(tracks[tracks >= 0]):
        rows = np.flatnonzero(tracks == track)
        named, unnamed = rows[numbers[rows] >= 0], rows[numbers[rows] < 0]
        if len(named):
            nearest = np.abs(frames[unnamed][:, None] - frames[named][None, :]).argmin(axis=1)
            numbers[unnamed] = numbers[named[nearest]]
    return players[numbers]


def unit(vectors: np.ndarray) -> np.ndarray:
    """Scale every row to length 1, so multiplying two rows says how alike they are (1 = same)."""
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)
