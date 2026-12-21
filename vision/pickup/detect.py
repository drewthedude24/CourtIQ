"""Run the models on a video and save what the who-shot steps need. This is the slow part.

Four models look at the video:
  people   YOLO26-L finds every person. It also knows "sports ball", which catches balls the next one misses.
  ball     CourtIQ's own model finds the ball and the rim.
  wrists   YOLO26-s pose finds the wrists, in a small picture cut around each person.
  looks    OSNet turns a picture of a person into 512 numbers, their "look". Two pictures of the same
           person give similar numbers. It sees clothes and body shape. Faces are not used.

The shooter only matters around a shot, so the models only look at frames from 2 s before each shot
to 0.5 s after it. People and looks also run on the frames the user tapped. Every other frame is skipped.

The looks need the `reid` package (requirements-pickup.txt). It is imported only when this runs.
"""
from collections import defaultdict
from pathlib import Path

import cv2 as cv
import numpy as np
import torch
from ultralytics import YOLO

from vision.pickup.tracks import overlap

BALL_MODEL = Path(__file__).resolve().parents[2] / "models" / "basketball_yolo.pt"
PERSON, SPORTS_BALL = 0, 32  # class numbers in YOLO26
BALL, RIM = 0, 1             # class numbers in CourtIQ's model
LEFT_WRIST, RIGHT_WRIST = 9, 10
# The players are small in a half-court picture, so the models look at it at 1280 pixels.
IMAGE_SIZE = 1280
# The tracker also uses unsure boxes, to follow someone who is half hidden.
MIN_PERSON, MIN_BALL, MIN_RIM, MIN_WRIST = 0.1, 0.2, 0.5, 0.3
# A look is taken of every reasonably sure person, on every third frame.
MIN_LOOK, LOOK_EVERY = 0.3, 3
# Frames looked at around each shot, in seconds. The rim search looks 0.34 s past the shot time.
BEFORE_S, AFTER_S = 2, 0.5
# Wrists: each reasonably sure person is cut out with 15% extra on every side and looked at at 192 pixels.
MIN_CROP, GROW, WRIST_IMAGE_SIZE = 0.3, 0.15, 192


def detect(video_path, fps, out_path, shot_times, tapped_frames):
    """Save one .npz file with the boxes, wrists and looks near each shot.

    fps: the frame rate the shot times were worked out with. The one in the file is not used, because
    a browser recording can have a wrong one.
    shot_times: when the ball reached the rim, in seconds. tapped_frames: frames the user tapped players on.
    """
    import supervision as sv
    from reid import ReIDModel

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    people, ball = load("yolo26l.pt", IMAGE_SIZE), load(BALL_MODEL, IMAGE_SIZE)
    pose = load("yolo26s-pose.pt", WRIST_IMAGE_SIZE)
    looks = ReIDModel.from_pretrained("osnet_x1_0_msmt17_combineall", device=device)
    if device == "cpu":
        # The same for the looks model: 54 ms a frame in OpenVINO on the server, over 2,000 in PyTorch.
        # `reid` has no setting for this, so its two inner parts are used directly.
        import openvino

        # The export is told that the number of crops changes from frame to frame.
        exported = torch.export.export(looks._backbone, (torch.zeros(2, 3, 256, 128),),
                                       dynamic_shapes=({0: torch.export.Dim("crops")},))
        fast = openvino.compile_model(openvino.convert_model(exported), "CPU")
        looks._embed_batch = lambda crops: fast(crops.numpy())[0]
    found = defaultdict(list)  # name -> one array per frame, joined at the end
    people_so_far = 0

    def run(model, pictures, imgsz=IMAGE_SIZE, **settings):
        return model.predict(pictures, imgsz=imgsz, device=device, verbose=False, **settings)

    def save(name, frame, rows):
        found[name].append(rows)
        found[name + "_frame"].append(np.full(len(rows), frame))

    video = cv.VideoCapture(str(video_path))
    near, tapped = near_shots(shot_times, fps), set(tapped_frames)
    wanted = near | tapped
    for frame in range(max(wanted) + 1):
        if frame not in wanted:
            if not video.grab():  # moves past the frame without turning it into a picture
                break
            continue
        read, picture = video.read()
        if not read:
            break
        found["frames_run"].append([frame])
        # Each row of `data` is x1, y1, x2, y2, confidence, class.
        seen = run(people, picture, conf=MIN_PERSON, classes=[PERSON, SPORTS_BALL])[0].boxes.data.cpu().numpy()
        persons = seen[seen[:, 5] == PERSON]
        save("person", frame, persons[:, :5])

        if frame in near:
            ball_seen = run(ball, picture, conf=MIN_BALL)[0].boxes.data.cpu().numpy()
            save("ball", frame, np.concatenate([
                ball_seen[ball_seen[:, 5] == BALL],
                seen[(seen[:, 5] == SPORTS_BALL) & (seen[:, 4] >= MIN_BALL)],
            ])[:, :4])
            save("rim", frame, ball_seen[(ball_seen[:, 5] == RIM) & (ball_seen[:, 4] >= MIN_RIM)][:, :4])

            boxes = persons[persons[:, 4] >= MIN_CROP, :4]
            crops = [crop_around(box, picture.shape[1], picture.shape[0]) for box in boxes]
            if crops:
                posed = run(pose, [picture[y0:y1, x0:x1] for x0, y0, x1, y1 in crops],
                            imgsz=WRIST_IMAGE_SIZE, conf=0.25)
                for box, (x0, y0, _, _), one in zip(boxes, crops, posed):
                    pose_boxes, joints = one.boxes.xyxy.cpu().numpy(), one.keypoints.data.cpu().numpy()
                    save("wrist", frame, wrists_in_crop(pose_boxes, joints, box, x0, y0))

        if frame % LOOK_EVERY == 0 or frame in tapped:
            sure = np.flatnonzero(persons[:, 4] >= MIN_LOOK)
            if len(sure):
                found["look"].append(looks.extract_embeddings(sv.Detections(xyxy=persons[sure, :4]), picture))
                found["look_person"].append(people_so_far + sure)  # which row of `person` each look is of
        people_so_far += len(persons)
    np.savez_compressed(
        out_path, fps=fps, **{name: np.concatenate(rows) for name, rows in found.items()}
    )


def load(weights, image_size):
    """A YOLO model. With no GPU (the server) it is the OpenVINO copy, made the first time: the same
    weights run by a faster CPU engine. On the server the people model took 385 ms a frame in OpenVINO
    and 1,712 in PyTorch, with the same boxes."""
    if torch.backends.mps.is_available():
        return YOLO(weights)
    copy = Path(str(weights).removesuffix(".pt") + "_openvino_model")
    return YOLO(copy if copy.is_dir() else YOLO(weights).export(format="openvino", imgsz=image_size, dynamic=True))


def near_shots(shot_times, fps):
    """The frame numbers from BEFORE_S before each shot to AFTER_S after it."""
    return {frame for time in shot_times
            for frame in range(max(0, round((time - BEFORE_S) * fps)), round((time + AFTER_S) * fps) + 1)}


def crop_around(box, width, height):
    """The box grown by GROW of its size on every side, kept inside the picture: x0, y0, x1, y1."""
    grow_x, grow_y = GROW * (box[2] - box[0]), GROW * (box[3] - box[1])
    return (int(max(0, box[0] - grow_x)), int(max(0, box[1] - grow_y)),
            int(min(width, box[2] + grow_x)), int(min(height, box[3] + grow_y)))


def wrists_in_crop(pose_boxes, joints, box, x0, y0):
    """One row per sure wrist of the person the crop was cut around: x, y in the whole picture, then `box`.

    pose_boxes, joints: what the pose model found in the crop, in crop pixels. (x0, y0): the crop's corner.
    """
    if not len(pose_boxes):
        return np.zeros((0, 6))
    # A crop can hold a neighbour too. The person is the pose box that overlaps `box` the most.
    best = overlap(box[None], pose_boxes + [x0, y0, x0, y0])[0].argmax()
    wrists = joints[best, [LEFT_WRIST, RIGHT_WRIST]]
    wrists = wrists[wrists[:, 2] >= MIN_WRIST]
    return np.array([[x + x0, y + y0, *box] for x, y, _ in wrists]).reshape(-1, 6)
