"""Run the models on a video and save what the who-shot steps need. This is the slow part.

Four models look at the video:
  people   YOLO26-L finds every person. It also knows "sports ball", which catches balls the next one misses.
  ball     CourtIQ's own model finds the ball and the rim.
  wrists   YOLO26-M pose finds each person's wrists.
  looks    OSNet turns a picture of a person into 512 numbers, their "look". Two pictures of the same
           person give similar numbers. It sees clothes and body shape. Faces are not used.

The looks need the `reid` package (requirements-pickup.txt). It is imported only when this runs.
"""
from collections import defaultdict
from pathlib import Path

import cv2 as cv
import numpy as np
import torch
from ultralytics import YOLO

BALL_MODEL = Path(__file__).resolve().parents[2] / "models" / "basketball_yolo.pt"
PERSON, SPORTS_BALL = 0, 32  # class numbers in YOLO26
BALL, RIM = 0, 1             # class numbers in CourtIQ's model
LEFT_WRIST, RIGHT_WRIST = 9, 10
# The players are small in a half-court picture, so the models look at it at 1280 pixels.
IMAGE_SIZE = 1280
BATCH = 8
# The tracker also uses unsure boxes, to follow someone who is half hidden.
MIN_PERSON, MIN_BALL, MIN_RIM, MIN_WRIST = 0.1, 0.2, 0.5, 0.3
# A look is taken of every reasonably sure person, on every third frame.
MIN_LOOK, LOOK_EVERY = 0.3, 3


def detect(video_path, out_path):
    """Save one .npz file with the boxes, wrists and looks of the whole video."""
    import supervision as sv
    from reid import ReIDModel

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    people, ball, pose = YOLO("yolo26l.pt"), YOLO(BALL_MODEL), YOLO("yolo26m-pose.pt")
    looks = ReIDModel.from_pretrained("osnet_x1_0_msmt17_combineall", device=device)
    found = defaultdict(list)  # name -> one array per frame, joined at the end
    people_so_far = 0

    def run(model, pictures, **settings):
        return model.predict(pictures, imgsz=IMAGE_SIZE, device=device, verbose=False, **settings)

    def save(name, frame, rows):
        found[name].append(rows)
        found[name + "_frame"].append(np.full(len(rows), frame))

    video = cv.VideoCapture(str(video_path))
    first = 0  # frame number of the first picture in the batch
    while pictures := read_batch(video):
        results = zip(
            pictures,
            run(people, pictures, conf=MIN_PERSON, classes=[PERSON, SPORTS_BALL]),
            run(ball, pictures, conf=MIN_BALL),
            run(pose, pictures, conf=0.25),
        )
        for frame, (picture, seen, ball_seen, posed) in enumerate(results, start=first):
            # Each row of `data` is x1, y1, x2, y2, confidence, class.
            seen, ball_seen = seen.boxes.data.cpu().numpy(), ball_seen.boxes.data.cpu().numpy()
            persons = seen[seen[:, 5] == PERSON]
            save("person", frame, persons[:, :5])
            save("ball", frame, np.concatenate([
                ball_seen[ball_seen[:, 5] == BALL],
                seen[(seen[:, 5] == SPORTS_BALL) & (seen[:, 4] >= MIN_BALL)],
            ])[:, :4])
            save("rim", frame, ball_seen[(ball_seen[:, 5] == RIM) & (ball_seen[:, 4] >= MIN_RIM)][:, :4])

            # One row per wrist: x, y, then the box of the person it belongs to.
            for box, joints in zip(posed.boxes.xyxy.cpu().numpy(), posed.keypoints.data.cpu().numpy()):
                wrists = joints[[LEFT_WRIST, RIGHT_WRIST]]
                wrists = wrists[wrists[:, 2] >= MIN_WRIST]
                save("wrist", frame, np.array([[x, y, *box] for x, y, _ in wrists]).reshape(-1, 6))

            if frame % LOOK_EVERY == 0:
                sure = np.flatnonzero(persons[:, 4] >= MIN_LOOK)
                if len(sure):
                    found["look"].append(looks.extract_embeddings(sv.Detections(xyxy=persons[sure, :4]), picture))
                    found["look_person"].append(people_so_far + sure)  # which row of `person` each look is of
            people_so_far += len(persons)
        first += len(pictures)
    np.savez_compressed(
        out_path, fps=video.get(cv.CAP_PROP_FPS), **{name: np.concatenate(rows) for name, rows in found.items()}
    )


def read_batch(video):
    pictures = []
    while len(pictures) < BATCH and (read := video.read())[0]:
        pictures.append(read[1])
    return pictures
