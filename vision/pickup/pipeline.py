"""Who took each shot? Runs the steps in order.

  detect.py      boxes, wrists and looks from the video
  tracks.py      one track per person, cut into pieces where people overlap
  players.py     a name for every piece, from a few tapped boxes per player
  ball_chain.py  the ball's path from the rim back to the release
  shooter.py     the last player with a wrist on the ball
"""
import numpy as np

from vision.pickup.ball_chain import balls_by_frame, carry_back, follow_back, rim_spot
from vision.pickup.players import name_boxes, tapped_boxes
from vision.pickup.shooter import who_shot, wrists_by_frame
from vision.pickup.tracks import cut_at_overlaps, link


def shooters_in_video(video_path, fps, shot_times, taps, found_path, cuts=()):
    """The shooter's name for every shot in a video, or None for "not sure". This is the slow call.

    fps: the frame rate the shot finder used. shot_times: when the ball reached the rim, in seconds.
    taps: {player name: [(frame, x, y), ...]}, where the user tapped them, in pixels of the video.
    found_path: the .npz file to save what the models found in.
    cuts: frames where the video jumps because it was edited, in order.
    """
    from vision.pickup.detect import detect  # needs packages that only this call uses

    detect(video_path, fps, found_path, shot_times, [frame for spots in taps.values() for frame, _, _ in spots])
    return shooters_in_found(dict(np.load(found_path)), shot_times, taps, cuts)


def shooters_in_found(found, shot_times, taps, cuts=()):
    """The same, from what detect.py already saved."""
    tracks, names = name_people(found, tapped_boxes(found, taps), cuts)
    return find_shooters(found, tracks, names, shot_times, cuts)


def name_people(found, taps, cuts):
    """The track number and the player's name of every person box.

    found: what detect.py saved. taps: {player name: rows of the person boxes the user tapped}.
    cuts: frames where the video jumps because it was edited, in order.
    """
    frames, boxes = found["person_frame"], found["person"][:, :4]
    tracks = link(frames, boxes, found["person"][:, 4], cuts)
    pieces = cut_at_overlaps(frames, boxes, tracks)
    return tracks, name_boxes(frames, tracks, pieces, found["look_person"], found["look"], taps)


def find_shooters(found, tracks, names, shot_times, cuts):
    """The shooter's name for every shot, or None for "not sure".

    shot_times: when the ball reached the rim, in seconds.
    """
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
        shooters.append(who_shot(path, wrists, tracks, names, fps))
    return shooters
