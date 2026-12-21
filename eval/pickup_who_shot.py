"""Score "who shot?" on the labeled pickup clip.

Run from the project root:  python -m eval.pickup_who_shot
Reads the hand-checked labels in eval/pickup_*.csv, runs the models on video/youtube/xQlSrT6644E.mp4
(about 7 minutes on a Mac) and prints how often the right player was named.

python -m eval.pickup_who_shot --replay  skips the video: it scores the boxes a full run saved in
eval/output/. Seconds instead of minutes.

The user's taps come from the labels: the first three clear boxes of each player are marked 1, 2, 3
in the "tapped" column of pickup_players.csv. It scores one tap per player, then all three.

The shot times come from the labels, so this does not count shots the detector misses.
"""
import csv
import sys
from pathlib import Path

import numpy as np

from vision.pickup.pipeline import find_shooters, name_people
from vision.pickup.tracks import overlap

PROJECT_ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = PROJECT_ROOT / "eval"
CLIP = "xQlSrT6644E"
VIDEO_PATH = PROJECT_ROOT / "video" / "youtube" / f"{CLIP}.mp4"
FOUND_PATH = EVAL_DIR / "output" / "pickup" / f"{CLIP}.npz"
GAME_2_START_S = 549.5
# A found box is the labeled person when the two overlap this much.
SAME_BOX = 0.6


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
    if "--replay" not in sys.argv:
        from vision.pickup.detect import detect

        FOUND_PATH.parent.mkdir(parents=True, exist_ok=True)
        detect(VIDEO_PATH, FOUND_PATH, [float(shot["time_s"]) for shot in read_csv("pickup_shooters.csv")],
               [int(label["frame"]) for label in read_csv("pickup_players.csv") if label["tapped"]])
    found = dict(np.load(FOUND_PATH))
    for taps in (1, 3):
        score(found, taps)


def score(found, taps):
    """Name everyone from this many taps per player, find the shooters, and print how it went."""
    people, shots = read_csv("pickup_players.csv"), read_csv("pickup_shooters.csv")
    cuts = [int(row["frame"]) for row in read_csv("pickup_cuts.csv")]
    tapped, others = {}, []
    for label in people:
        if label["tapped"] and int(label["tapped"]) <= taps:
            tapped.setdefault(label["player"], []).append(find_box(found, label))
        else:
            others.append(label)
    # Only frames near a shot or tapped were looked at, so only the labels on them can be named.
    looked_at = set(found["frames_run"].tolist())
    others = [label for label in others if int(label["frame"]) in looked_at]
    tracks, names = name_people(found, tapped, cuts)
    shooters = find_shooters(found, tracks, names, [float(shot["time_s"]) for shot in shots], cuts)

    print(f"\n## Taps per player: {taps}\n")
    rows = [find_box(found, label) for label in others]
    named = sum(row is not None and names[row] == label["player"] for row, label in zip(rows, others))
    print(f"Named {named} of {len(others)} labeled player boxes right ({named / len(others):.1%}).\n")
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
