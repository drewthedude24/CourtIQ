"""Score "who shot?" on the labeled pickup clip.

Run from the project root:  python -m eval.pickup_who_shot
Reads the hand-checked labels in eval/pickup_*.csv, runs the models on video/youtube/xQlSrT6644E.mp4
(about 7 minutes on a Mac) and prints how often the right player was named.

python -m eval.pickup_who_shot --replay  skips the video: it scores the boxes a full run saved in
eval/output/. Seconds instead of minutes.

It scores two ways to know who is who. First the way the app does it: the people are found by
themselves, and each one gets the name of the real player who took most of their shots. Then, to compare
with, three boxes of each player are given: the ones marked 1, 2, 3 in the "tapped" column of
pickup_players.csv.

The shot times come from the labels, so this does not count shots the detector misses.

python -m eval.pickup_who_shot --end-to-end  is the score of the whole thing: the shot detector finds the
shots, with the website's settings, and its times are used. Every shot it misses counts against it.
Add --replay to score the last such run again.
"""
import csv
import json
import sys
import time
from collections import Counter
from pathlib import Path

import cv2 as cv
import numpy as np

from eval.score import match_shots
from vision.pickup.pipeline import find_shooter_boxes, name_people, name_shooters, shooters_in_found, shooters_in_video
from vision.pickup.tracks import overlap

PROJECT_ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = PROJECT_ROOT / "eval"
CLIP = "xQlSrT6644E"
VIDEO_PATH = PROJECT_ROOT / "video" / "youtube" / f"{CLIP}.mp4"
FOUND_PATH = EVAL_DIR / "output" / "pickup" / f"{CLIP}.npz"
# What an --end-to-end run saves: the shot detector's files, and what the who-shot models found.
SHOTS_DIR = FOUND_PATH.with_name(f"{CLIP}_end_to_end")
SHOTS_FOUND_PATH = SHOTS_DIR / "who_shot.npz"
GAME_2_START_S = 549.5
# A found box is the labeled person when the two overlap this much.
SAME_BOX = 0.6
# A detected shot is the labeled one when they are this close in time.
SAME_SHOT_S = 1.0


def read_csv(name):
    with (EVAL_DIR / name).open() as f:
        return list(csv.DictReader(f))


def find_box(found, label):
    """The row of the person box that matches a labeled box, or None."""
    rows = np.flatnonzero(found["person_frame"] == int(label["frame"]))
    box = np.array([[float(label[k]) for k in ("x1", "y1", "x2", "y2")]])
    shared = overlap(box, found["person"][rows, :4])[0]
    return rows[shared.argmax()] if shared.max(initial=0) >= SAME_BOX else None


def tally(shots, shooters):
    """How many shots got the right name, a wrong name, and no name."""
    right = sum(name == shot["shooter"] for shot, name in zip(shots, shooters))
    not_sure = shooters.count(None)
    return right, len(shots) - right - not_sure, not_sure


def main():
    if "--end-to-end" in sys.argv:
        end_to_end()
        return
    if "--replay" not in sys.argv:
        from vision.pickup.detect import detect

        FOUND_PATH.parent.mkdir(parents=True, exist_ok=True)
        detect(VIDEO_PATH, video_fps(), FOUND_PATH, [float(shot["time_s"]) for shot in read_csv("pickup_shooters.csv")],
               [int(label["frame"]) for label in read_csv("pickup_players.csv") if label["tapped"]])
    found = dict(np.load(FOUND_PATH))
    shots = read_csv("pickup_shooters.csv")
    cuts = [int(row["frame"]) for row in read_csv("pickup_cuts.csv")]
    times = [float(shot["time_s"]) for shot in shots]

    print("\n## People found by themselves, as in the app")
    people, _ = shooters_in_found(found, times, cuts)
    names = main_players(zip(people, (shot["shooter"] for shot in shots)))
    print_people(people, names)
    print_score(shots, [names.get(person) for person in people])

    print("\n## Three boxes of each player given")
    print_score(shots, shooters_from_marked_boxes(found, times, cuts))


def main_players(pairs):
    """{person: the player who took most of the shots given to that person}, from (person, real shooter) pairs."""
    shots = {}
    for person, player in pairs:
        if person is not None:
            shots.setdefault(person, Counter())[player] += 1
    return {person: players.most_common(1)[0][0] for person, players in shots.items()}


def print_people(people, names):
    """How many people the shots were given to, for how many real players."""
    print(f"\n{len(set(people) - {None})} people with shots, for {len(set(names.values()))} real players: "
          + ", ".join(f"{person} is {names[person]}" for person in sorted(names)))


def video_fps():
    return cv.VideoCapture(str(VIDEO_PATH)).get(cv.CAP_PROP_FPS)


def end_to_end():
    """Find the shots, then who took them, the way the website will. Print the score."""
    if "--replay" not in sys.argv:
        from backend.app import load_vision_processor

        start = time.perf_counter()
        events = load_vision_processor()(str(VIDEO_PATH), str(SHOTS_DIR))
        shots_done = time.perf_counter()
        shooters_in_video(VIDEO_PATH, video_fps(), [event["timestamp_s"] for event in events], SHOTS_DIR)
        print(f"\nFinding the shots took {shots_done - start:.0f} s, "
              f"who shot {time.perf_counter() - shots_done:.0f} s.")

    with (SHOTS_DIR / "shot_events.jsonl").open() as f:
        events = [json.loads(line) for line in f]
    found = dict(np.load(SHOTS_FOUND_PATH))
    times = [event["timestamp_s"] for event in events]
    cuts = [int(row["frame"]) for row in read_csv("pickup_cuts.csv")]
    for title, known_cuts in (("No cuts given, as in the app", ()), ("Cuts marked by hand", cuts)):
        print(f"\n## {title}")
        score_end_to_end(events, shooters_in_found(found, times, known_cuts)[0])


def score_end_to_end(events, people):
    """Print how many of all the labeled shots were found and given the right name and result."""
    labels = [(float(shot["time_s"]), (shot["result"].upper(), shot["shooter"]))
              for shot in read_csv("pickup_shooters.csv")]
    detected = [(event["timestamp_s"], (event["result"], person)) for event, person in zip(events, people)]
    pairs, missed, false = match_shots(labels, detected, window_s=SAME_SHOT_S)
    names = main_players((person, shooter) for (_, (_, shooter)), (_, (_, person)) in pairs)
    print_people(people, names)

    right = result_right = both_right = not_sure = 0
    for (time_s, (result, shooter)), (_, (said_result, person)) in pairs:
        said = names.get(person)
        right += said == shooter
        not_sure += said is None
        result_right += said_result == result
        both_right += (said_result, said) == (result, shooter)
        if said != shooter:
            print(f"  {time_s} s: was {shooter}, said {said or 'not sure'}")
    print("  missed: " + ", ".join(f"{time_s} s" for time_s, _ in missed))
    print("  not a labeled shot: " + ", ".join(f"{time_s:.1f} s ({names.get(person, person) or 'not sure'})" for time_s, (_, person) in false))

    print(f"\n| Of all {len(labels)} shots | |\n|---|---|")
    print(f"| Right shooter | {right} ({right / len(labels):.0%}) |")
    print(f"| Wrong shooter | {len(pairs) - right - not_sure} |")
    print(f"| Not sure | {not_sure} |")
    print(f"| Missed shot | {len(missed)} |")
    print(f"| Right shooter and right make/miss | {both_right} ({both_right / len(labels):.0%}) |")
    print(f"\nMake/miss right on {result_right} of {len(pairs)} found shots ({result_right / len(pairs):.0%}).")
    named = sum(person is not None for _, (_, person) in false)
    print(f"False shots: {len(false)}, and {named} of them went to a person.")


def shooters_from_marked_boxes(found, times, cuts):
    """The shooters when three boxes of each player are given. Also prints how many other boxes were named right."""
    tapped, others = {}, []
    for label in read_csv("pickup_players.csv"):
        if label["tapped"]:
            tapped.setdefault(label["player"], []).append(find_box(found, label))
        else:
            others.append(label)
    # Only frames near a shot or marked were looked at, so only the labels on them can be named.
    looked_at = set(found["frames_run"].tolist())
    others = [label for label in others if int(label["frame"]) in looked_at]
    tracks, names = name_people(found, tapped, cuts)
    rows = [find_box(found, label) for label in others]
    named = sum(row is not None and names[row] == label["player"] for row, label in zip(rows, others))
    print(f"\nNamed {named} of {len(others)} labeled player boxes right ({named / len(others):.1%}).")
    return name_shooters(names, find_shooter_boxes(found, tracks, times, cuts))


def print_score(shots, shooters):
    """Print how many of the labeled shots got the right name, a wrong one, or none."""
    print()
    for shot, shooter in zip(shots, shooters):
        if shooter != shot["shooter"]:
            print(f"  {shot['time_s']} s {shot['kind']}: was {shot['shooter']}, said {shooter or 'not sure'}")

    groups = {"All": shots}
    for kind in ("jumper", "layup", "tip", "other"):
        groups[kind.capitalize()] = [shot for shot in shots if shot["kind"] == kind]
    groups["Game 1"] = [shot for shot in shots if float(shot["time_s"]) < GAME_2_START_S]
    groups["Game 2"] = [shot for shot in shots if float(shot["time_s"]) >= GAME_2_START_S]
    said = {shot["time_s"]: shooter for shot, shooter in zip(shots, shooters)}
    print("\n| Shots | Count | Right | Wrong | Not sure |\n|---|---|---|---|---|")
    for title, group in groups.items():
        counts = tally(group, [said[shot["time_s"]] for shot in group])
        print(f"| {title} | {len(group)} | " + " | ".join(map(str, counts)) + " |")
    right, wrong, _ = tally(shots, shooters)
    print(f"\nRight on {right} of {len(shots)} shots ({right / len(shots):.0%}). "
          f"When it gave a name, right on {right} of {right + wrong} ({right / (right + wrong):.0%}).")


if __name__ == "__main__":
    main()
