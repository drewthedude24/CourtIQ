"""Who took each shot? Runs the steps in order.

  detect.py      boxes, wrists and looks from the video
  tracks.py      one track per person, cut into pieces where people overlap
  people.py      the people who play, by joining the pieces that look alike, and pictures of them
  players.py     one of those people for every box
  ball_chain.py  the ball's path from the rim back to the release
  shooter.py     the last player with a wrist on the ball
"""
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np

from vision.pickup.ball_chain import balls_by_frame, carry_back, follow_back, rim_spot
from vision.pickup.people import find_people, is_like, save_body_pictures
from vision.pickup.players import name_boxes
from vision.pickup.shooter import shooter_boxes, wrists_by_frame
from vision.pickup.tracks import cut_at_overlaps, link


def shooters_in_video(
    video_path: str | Path,
    fps: float,
    shot_times: list[float],
    output_directory: Path,
    on_progress: Callable[[int, int], None] = lambda done, total: None,
) -> list[int | None]:
    """Who took every shot in a video. This is the slow call.

    Returns one number per shot: 1 is the person with the most shots, 2 the next, None is "not sure".
    Saves pictures of person 1 in output_directory as players/1_0.jpg, 1_1.jpg and 1_2.jpg, and so on,
    and what the models found as who_shot.npz.
    fps: the frame rate the shot finder used. shot_times: when the ball reached the rim, in seconds.
    on_progress(done, total) counts the video frames the models have looked at.
    """
    from vision.pickup.detect import detect  # needs packages that only this call uses

    found_path = output_directory / "who_shot.npz"
    detect(video_path, fps, found_path, shot_times, on_progress=on_progress)
    found = dict(np.load(found_path))
    shooters, people = shooters_in_found(found, shot_times)
    save_body_pictures(video_path, found, people, output_directory)
    return shooters


def shooters_in_found(
    found: dict, shot_times: list[float], cuts: Sequence[int] = ()
) -> tuple[list[int | None], dict[int, np.ndarray]]:
    """The shooter's number for every shot, and {number: rows of their boxes}, from what detect.py saved.

    cuts: frames where the video jumps because it was edited, in order. The app doesn't know them.
    """
    not_sure = [None] * len(shot_times), {}
    if "look" not in found:
        return not_sure  # no people in the video
    tracks, pieces = follow_people(found, cuts)
    people = dict(enumerate(find_people(found["person_frame"], pieces, found["look_person"], found["look"])))
    if not people:
        return not_sure

    names = name_boxes(found["person_frame"], tracks, pieces, found["look_person"], found["look"], people)
    boxes = find_shooter_boxes(found, tracks, shot_times, cuts)
    shooters = [
        person if person is not None and is_like(found, tracks, pieces, rows[0], people[person]) else None
        for person, rows in zip(name_shooters(names, boxes), boxes)
    ]
    by_shots = Counter(person for person in shooters if person is not None).most_common()
    numbers = {person: number for number, (person, _) in enumerate(by_shots, start=1)}
    return ([numbers.get(person) for person in shooters],
            {number: people[person] for person, number in numbers.items()})


def follow_people(found, cuts):
    """The track number and the piece number of every person box."""
    frames, boxes = found["person_frame"], found["person"][:, :4]
    tracks = link(frames, boxes, found["person"][:, 4], cuts)
    return tracks, cut_at_overlaps(frames, boxes, tracks)


def name_people(found: dict, known: dict[str, list[int]], cuts: Sequence[int]) -> tuple[np.ndarray, np.ndarray]:
    """The track number and the player's name of every person box, when some boxes are already known.

    known: {player name: rows of person boxes that show them}.
    """
    tracks, pieces = follow_people(found, cuts)
    return tracks, name_boxes(found["person_frame"], tracks, pieces, found["look_person"], found["look"], known)


def find_shooter_boxes(
    found: dict, tracks: np.ndarray, shot_times: list[float], cuts: Sequence[int]
) -> list[list[int]]:
    """For every shot, the rows of the shooter's boxes while they had the ball. Empty for "not sure"."""
    fps = float(found["fps"])
    rim = rim_spot(found["rim"])
    balls = balls_by_frame(found["ball_frame"], found["ball"])
    wrists = wrists_by_frame(
        found["wrist_frame"], found["wrist"], found["person_frame"], found["person"][:, :4], tracks)
    shooters = []
    for time in shot_times:
        rim_frame = round(time * fps)
        last_cut = max((cut for cut in cuts if cut <= rim_frame), default=0)
        path = carry_back(follow_back(balls, rim, rim_frame, last_cut, fps), fps)
        shooters.append(shooter_boxes(path, wrists, tracks, fps))
    return shooters


def name_shooters(names: np.ndarray, boxes: list[list[int]]) -> list:
    """The name most of each shooter's boxes have, or None for "not sure". names: one per person box."""
    return [Counter(names[rows]).most_common(1)[0][0] if rows else None for rows in boxes]
