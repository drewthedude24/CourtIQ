"""Score the shot detector against hand labels.

Run from the project root:  python -m eval.score
Reads eval/labels.csv (clip,time_s,result), runs the detector on each clip in video/
with the same settings as the website, and prints a results table.

python -m eval.score --pickup  scores the pickup games in eval/pickup_shots.csv instead, and also
splits the score by kind of shot (jumper, layup, tip).

python -m eval.score --replay  skips the video and YOLO: it re-runs only the shot rules on
the detections a full run saved in eval/output/. Seconds instead of minutes, for trying
rule changes. Reported numbers always come from a full run.
"""
import csv
import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LABELS_PATH = PROJECT_ROOT / "eval" / "labels.csv"
PICKUP_LABELS_PATH = PROJECT_ROOT / "eval" / "pickup_shots.csv"
VIDEO_DIR = PROJECT_ROOT / "video"
OUTPUT_DIR = PROJECT_ROOT / "eval" / "output"
# A detection counts as the same shot if it is this close in time to the label.
MATCH_WINDOW_S = 2.0
# Labeled shots that count neither for nor against: taken while no game was on, cut off by an edit,
# shown in a replay, or too unclear to call.
NOT_SCORED = "not scored"


def match_shots(
    labels: list[tuple], detections: list[tuple], window_s: float = MATCH_WINDOW_S
) -> tuple[list[tuple], list[tuple], list[tuple]]:
    """Pair labeled shots with detections, closest times first, each used once.

    labels and detections are lists of (time_s, result).
    Returns (pairs, missed labels, false detections).
    """
    close = sorted(
        (abs(detection_time - label_time), i, j)
        for i, (label_time, _) in enumerate(labels)
        for j, (detection_time, _) in enumerate(detections)
        if abs(detection_time - label_time) <= window_s
    )
    used_labels, used_detections, pairs = set(), set(), []
    for _, i, j in close:
        if i not in used_labels and j not in used_detections:
            used_labels.add(i)
            used_detections.add(j)
            pairs.append((labels[i], detections[j]))
    pairs.sort()
    missed = [label for i, label in enumerate(labels) if i not in used_labels]
    false = [detection for j, detection in enumerate(detections) if j not in used_detections]
    return pairs, missed, false


def count_by_kind(kinds, pairs, missed):
    """{kind: [real shots, found, make/miss right]}. kinds gives each label's kind by its time."""
    counts = {}
    for (label_time, label_result), (_, detection_result) in pairs:
        count = counts.setdefault(kinds[label_time], [0, 0, 0])
        count[0] += 1
        count[1] += 1
        count[2] += label_result == detection_result
    for label_time, _ in missed:
        counts.setdefault(kinds[label_time], [0, 0, 0])[0] += 1
    return counts


def replay(clip):
    """Shot events from the detections saved for this clip, without touching the video."""
    from vision.detection.rim_shot_detector import RimShotDetector

    detector = RimShotDetector()
    with (OUTPUT_DIR / Path(clip).stem / "frames.jsonl").open() as f:
        frames = [json.loads(line) for line in f]
    results = [detector.update(frame["detections"], frame["timestamp_s"]) for frame in frames]
    results.append(detector.finish())
    return [
        {"timestamp_s": result["shot_time_s"], "result": result["result"]}
        for result in results
        if result and result["event"]
    ]


def main():
    if "--replay" in sys.argv:
        run_detector = replay
    else:
        # Imported here so the tests can use match_shots without loading the models.
        from vision.process_video import process_video

        def run_detector(clip):
            print(f"Running the detector on {clip}...")
            return process_video(str(VIDEO_DIR / clip), str(OUTPUT_DIR / Path(clip).stem))

    labels, kinds = {}, {}
    with (PICKUP_LABELS_PATH if "--pickup" in sys.argv else LABELS_PATH).open() as f:
        for row in csv.DictReader(f):
            labels.setdefault(row["clip"], []).append((float(row["time_s"]), row["result"].upper()))
            kinds.setdefault(row["clip"], {})[float(row["time_s"])] = row.get("kind", "shot")

    start = time.perf_counter()
    rows = []
    by_kind = {}
    for clip, clip_labels in labels.items():
        events = run_detector(clip)
        detections = [(event["timestamp_s"], event["result"]) for event in events]
        pairs, missed, false = match_shots(clip_labels, detections)
        kind = kinds[clip]
        pairs = [pair for pair in pairs if kind[pair[0][0]] != NOT_SCORED]
        missed = [label for label in missed if kind[label[0]] != NOT_SCORED]
        for name, count in count_by_kind(kind, pairs, missed).items():
            by_kind[name] = [a + b for a, b in zip(by_kind.get(name, [0, 0, 0]), count)]

        right = 0
        for (label_time, label_result), (detection_time, detection_result) in pairs:
            if label_result == detection_result:
                right += 1
            else:
                print(f"  wrong call at {label_time:.1f} s: was {label_result}, detector said {detection_result}")
        for label_time, label_result in missed:
            print(f"  missed shot at {label_time:.1f} s ({label_result})")
        for detection_time, detection_result in false:
            print(f"  false detection at {detection_time:.1f} s ({detection_result})")
        rows.append((clip, len(pairs) + len(missed), len(pairs), right, len(missed), len(false)))

    totals = ("Total",) + tuple(sum(row[k] for row in rows) for k in range(1, 6))
    print()
    print("| Clip | Real shots | Found | Make/miss right | Missed | False detections |")
    print("|---|---|---|---|---|---|")
    for row in rows + [totals]:
        print("| " + " | ".join(str(value) for value in row) + " |")
    if "--pickup" in sys.argv:
        print()
        print("| Kind | Real shots | Found | Make/miss right |")
        print("|---|---|---|---|")
        for name, count in sorted(by_kind.items()):
            print(f"| {name} | " + " | ".join(str(value) for value in count) + " |")
    _, shots, found, right, _, false = totals
    print()
    # max(..., 1) keeps a run with no shots from dividing by zero.
    print(f"Found {found} of {shots} shots ({found / max(shots, 1):.0%}).")
    print(f"Called make/miss right on {right} of {found} found shots ({right / max(found, 1):.0%}).")
    print(f"False detections: {false}.")
    print(f"Fully correct (found and called right): {right} of {shots} ({right / max(shots, 1):.0%}).")
    print(f"Run time: {time.perf_counter() - start:.0f} s.")


if __name__ == "__main__":
    main()
