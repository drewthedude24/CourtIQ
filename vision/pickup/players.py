"""Name every person box, from a few tapped boxes per player.

A look is the list of numbers a model gives for a picture of a person (see detect.py).
Each piece of track gets the average look of its boxes. On every frame, the pieces that are there
are matched to the players all at once, so two boxes never get the same name. A piece keeps the
name it was given most often.
"""
from collections import Counter

import lap
import numpy as np

from vision.pickup.tracks import rows_by_frame


def name_boxes(frames, tracks, pieces, look_rows, looks, taps):
    """The player's name for every box, or None.

    look_rows: which box each look was taken of, in order.
    taps: {player name: the boxes the user tapped}. A look must have been taken of each.
    """
    players = np.array([*taps, None], dtype=object)  # the last one, number -1, is "no name"
    looks = unit(looks)
    tapped = unit(np.array([looks[np.searchsorted(look_rows, boxes)].mean(axis=0) for boxes in taps.values()]))

    # The average look of each piece, and how much it is like each tapped player.
    look_pieces = pieces[look_rows]
    usable = look_pieces >= 0
    total = np.zeros((pieces.max() + 1, looks.shape[1]))
    np.add.at(total, look_pieces[usable], looks[usable])
    likeness = unit(total) @ tapped.T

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


def tapped_boxes(found, taps):
    """{player name: rows of the person boxes they were tapped on}, the way name_boxes wants them.

    found: what detect.py saved. taps: {player name: [(frame, x, y), ...]}, in pixels of the video.
    A tap picks the smallest box around it. Only boxes with a look count, so a box the people model
    was unsure of can't catch the tap. A tap on nobody is skipped, and so is a box that was tapped
    for two players, since it can't say which of them it is.
    """
    boxes = {}
    for player, spots in taps.items():
        boxes[player] = []
        for frame, x, y in spots:
            rows = found["look_person"][found["person_frame"][found["look_person"]] == frame]
            left, top, right, bottom = found["person"][rows, :4].T
            around = (left <= x) & (x <= right) & (top <= y) & (y <= bottom)
            if around.any():
                size = np.where(around, (right - left) * (bottom - top), np.inf)
                boxes[player].append(int(rows[size.argmin()]))

    owners = Counter(row for rows in boxes.values() for row in set(rows))
    boxes = {player: [row for row in rows if owners[row] == 1] for player, rows in boxes.items()}
    for player, rows in boxes.items():
        if not rows:
            raise ValueError(f"No tap on {player} landed on a person of their own. Tap them again.")
    return boxes


def unit(vectors):
    """Scale every row to length 1, so multiplying two rows says how alike they are (1 = same)."""
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)
