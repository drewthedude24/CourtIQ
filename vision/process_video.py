"""Find the shots in a video. process_video() is the one function to call."""
import json
import os
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2 as cv
import torch

from vision.detection.ball_path import LAG, BallPath
from vision.detection.rim_shot_detector import RimShotDetector
from vision.detection.yolo_detector import YoloDetector
from vision.form.shot_form import ball_and_hoop
from vision.form_pass import FormPass
from vision.video import overlay
from vision.video.video_reader import VideoReader
from vision.video.video_writer import start_video_writer


# The size of the picture the detector works on.
DETECTOR_SIZE = (1280, 720)
# The annotated video is saved smaller than the detector's picture: it encodes faster and
# still fills a phone screen.
ANNOTATED_SIZE = (960, 540)
# YOLO shrinks what it looks at to these sizes: the full frame, and the zoomed-in crop at the rim.
FULL_FRAME_IMAGE_SIZE = 640
# Focus crops are about 300x430 pixels, so 448 runs them near their real size
# instead of blowing them up to 640, which cost more than the full frame.
FOCUS_IMAGE_SIZE = 448
# Until the hoop is found, the full frame is looked at in this size. A hoop far from the camera is too
# small to see at 640. Once it is found, the zoomed-in crop around it is enough to keep following it.
FIND_HOOP_IMAGE_SIZE = 960
CONFIDENCE_THRESHOLD = 0.12
# While no ball is near the rim, the detector only looks at every 6th frame. ball_path.py
# works out where the ball was on the frames in between.
DETECT_EVERY = 6
# The zoomed-in look at the rim costs much less than the full frame, so it runs more often. In a dim
# gym a blurry ball is at the rim for about 0.3 seconds and the model sees it on only some frames.
RIM_EVERY = 2

yolo_detector = YoloDetector(
    confidence_threshold=CONFIDENCE_THRESHOLD,
    image_size=FULL_FRAME_IMAGE_SIZE,
    focus_image_size=FOCUS_IMAGE_SIZE,
)


def process_video(
    input_path: str,
    output_folder: str | Path,
    on_progress: Callable[[str, int, int | None], None] = lambda stage, done, total: None,
    fps: float | None = None,
    still_recording: Callable[[], bool] | None = None,
    on_shot: Callable[[dict], None] = lambda event: None,
) -> list[dict]:
    """Find the shots in a video. on_progress(stage, done, total) is called as the work moves
    along: stage "detect" counts video frames, then stage "form" counts shots. The form pass
    runs next to the detector, so by then most shots are already measured.

    Live session: pass still_recording (see VideoReader) to read a file that is still growing,
    and fps, since the frame rate in a growing file's header can't be trusted. The number of
    frames isn't known yet, so "detect" progress has None as its total.

    on_shot(event) is called once when a shot is decided, and once more for that shot when its
    form numbers are filled in (event["form"]). That second call comes from the form thread."""
    fps, frame_count, width, height = video_facts(input_path, fps, still_recording)
    detector_size = fit_size(width, height, DETECTOR_SIZE)
    annotated_size = fit_size(width, height, ANNOTATED_SIZE)
    # The frames come from ffmpeg, already shrunk to the detector's size.
    video = VideoReader(input_path, *detector_size, still_recording)

    output_path = Path(output_folder)
    output_path.mkdir(parents=True, exist_ok=True)
    save_configuration(output_path, detector_size, annotated_size)
    # Seconds spent in each part of the work, summed over all frames (saved to timings.json).
    timings = dict.fromkeys(
        ["read_resize", "ball_detector", "tracking_and_shots",
         "drawing", "video_write", "json_write", "form"],
        0.0,
    )
    annotated_video = AnnotatedVideo(output_path, fps, detector_size, annotated_size, timings)
    form_pass = FormPass(video, fps, yolo_detector, output_path, on_shot)

    start = time.perf_counter()
    try:
        shot_events = find_shots(
            video, fps, annotated_video, form_pass, timings, on_shot,
            on_frame=lambda done: on_progress("detect", done, frame_count),
        )
    finally:
        video_written = annotated_video.close()
        video.release()
    if not video_written:
        raise RuntimeError("ffmpeg could not write annotated.mp4")

    form_pass.finish(on_progress)
    timings["form"] = form_pass.seconds
    with (output_path / "shot_events.jsonl").open("w", encoding="utf-8") as event_file:
        for event in shot_events:
            event_file.write(json.dumps(event) + "\n")

    timings = {stage: round(seconds, 2) for stage, seconds in timings.items()}
    timings["total"] = round(time.perf_counter() - start, 2)
    timings["frames"] = len(form_pass.frame_notes)
    (output_path / "timings.json").write_text(json.dumps(timings, indent=2), encoding="utf-8")
    return shot_events


def video_facts(input_path, fps, still_recording):
    """(fps, number of frames, width, height). An fps that is passed in wins over the file's own, and a
    video that is still recording has None as its number of frames."""
    cap = cv.VideoCapture(input_path)
    try:
        if not cap.isOpened():
            raise RuntimeError(f"Could not open video: {input_path}")
        fps = fps or cap.get(cv.CAP_PROP_FPS)
        if fps <= 0:
            raise RuntimeError(f"Video has no valid FPS value: {input_path}")
        width = int(cap.get(cv.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv.CAP_PROP_FRAME_HEIGHT))
        if width <= 0 or height <= 0:
            raise RuntimeError(f"Video has no valid frame size: {input_path}")
        frame_count = None if still_recording else int(cap.get(cv.CAP_PROP_FRAME_COUNT))
        return fps, frame_count, width, height
    finally:
        cap.release()


def fit_size(width, height, bounds):
    """Fit a picture into the bounds without stretching it. Bounds are turned on their side for portrait."""
    max_width, max_height = bounds
    if (height > width) != (max_height > max_width):
        max_width, max_height = max_height, max_width
    scale = min(max_width / width, max_height / height)
    # Both sides are even numbers, which the video formats need.
    return max(2, int(round(width * scale / 2.0)) * 2), max(2, int(round(height * scale / 2.0)) * 2)


def save_configuration(output_path, detector_size, annotated_size):
    """Save the settings this run used, next to its results."""
    configuration = {
        "inference_resolution": list(detector_size),
        "output_resolution": list(annotated_size),
        "frame_coordinates": "inference_resolution",
        "full_frame_imgsz": FULL_FRAME_IMAGE_SIZE,
        "focus_crop_imgsz": FOCUS_IMAGE_SIZE,
        "detect_every": DETECT_EVERY,
        "confidence_threshold": CONFIDENCE_THRESHOLD,
        "video_codec": "h264",
    }
    (output_path / "configuration.json").write_text(json.dumps(configuration, indent=2), encoding="utf-8")


def add_time(timings, stage, start):
    """Add the seconds since `start` to `stage` and return the current time."""
    now = time.perf_counter()
    timings[stage] += now - start
    return now


def find_shots(video, fps, annotated_video, form_pass, timings, on_shot, on_frame):
    """The main loop: look at every frame, and hand each one on to be drawn and each shot to be measured.
    on_frame(done) is called after each frame. Returns the shots."""
    # Each clip needs fresh state so a previous clip cannot affect the next one.
    shot_detector = RimShotDetector()
    shot_events = []
    score = {"makes": 0, "misses": 0}
    frame_index = 0

    def count(shot_result):
        score["makes"] += shot_result["result"] == "MAKE"
        score["misses"] += shot_result["result"] == "MISS"

    def add_shot(shot_result):
        event = {
            "shot_id": shot_result["shot_id"],
            "frame_index": frame_index,
            # When the ball reached the rim, not when the result was decided.
            "timestamp_s": shot_result["shot_time_s"],
            "result": shot_result["result"],
            "reason": shot_result["reason"],
            "rim_center": shot_result["rim_center"],
            **score,
        }
        shot_events.append(event)
        on_shot(event)
        form_pass.add_shot(event)

    # A helper thread works one frame ahead of the loop below: it reads the next frame and,
    # when asked to, runs the full-frame ball detector on it. Neither needs anything from the
    # frame before. The zoomed-in rim crop does (it follows the rim), so it stays in the loop.
    ahead_timings = {"read_resize": 0.0, "ball_detector": 0.0}
    with ThreadPoolExecutor(max_workers=1) as helper:
        next_frame = helper.submit(read_frame, video, ahead_timings, True, True)
        while True:
            use_all_cores()
            read = next_frame.result()
            if read is None:
                break
            # The detector looks at every DETECT_EVERY-th frame, and at every frame while a
            # ball is near the rim or on its way there. The helper has to be told one frame early.
            next_frame = helper.submit(
                read_frame, video, ahead_timings,
                (frame_index + 1) % DETECT_EVERY == 0 or shot_detector.every_frame_wanted,
                not shot_detector.has_hoop(),
            )
            yuv, frame, full_detections = read

            # This is source-video time, not how long processing takes.
            timestamp_s = frame_index / fps
            t = time.perf_counter()
            # On a frame the detector skipped there are no detections, or only those near the
            # rim for the shot detector. ball_path.py fills in the ball later.
            detected = full_detections is not None
            detections = []
            if detected or frame_index % RIM_EVERY == 0:
                detections = yolo_detector.detect_focus_regions(
                    frame,
                    focus_regions=[shot_detector.get_focus_region(frame.shape)],
                    full_detections=full_detections or [],
                )
            t = add_time(timings, "ball_detector", t)

            shot_result = shot_detector.update(detections, timestamp_s)
            form_pass.add_frame(yuv, {
                "t": timestamp_s, **ball_and_hoop(detections if detected else []),
                "rim": shot_result["rim_center"], "detected": detected,
            })
            if shot_result["event"]:
                count(shot_result)
            add_time(timings, "tracking_and_shots", t)

            annotated_video.add(frame, {
                "frame_index": frame_index,
                "timestamp_s": timestamp_s,
                "detector_ran": detected,
                "detections": detections,
                "shot_result": shot_result,
                "score": dict(score),
            })
            if shot_result["event"]:
                add_shot(shot_result)
            frame_index += 1
            on_frame(frame_index)

    # The video can end while a shot is still being watched.
    last_result = shot_detector.finish()
    if last_result:
        count(last_result)
        add_shot(last_result)
    annotated_video.finish()
    # The helper thread ran next to the loop, so the stages add up to more than the total.
    for stage, seconds in ahead_timings.items():
        timings[stage] += seconds
    return shot_events


def read_frame(video, timings, detect, find_hoop):
    """The next frame, as (raw frame, picture, full-frame detections). The detections are None when
    `detect` is False. Gives None at the end of the video."""
    t = time.perf_counter()
    yuv = video.read()
    if yuv is None:
        return None
    frame = video.picture(yuv)
    t = add_time(timings, "read_resize", t)
    image_size = FIND_HOOP_IMAGE_SIZE if find_hoop else None
    full_detections = yolo_detector.detect_full_frame(frame, image_size) if detect else None
    add_time(timings, "ball_detector", t)
    return yuv, frame, full_detections


def use_all_cores():
    """Ultralytics lowers PyTorch to min(8, cores - 1) threads the first time a model runs. In Docker
    that was the slowest setting: all cores ran both models 2 to 4x faster. Called every frame, since
    that first run happens mid-loop. Not on a Mac with a GPU, where all cores made the pose model slower."""
    if not torch.backends.mps.is_available():
        torch.set_num_threads(os.cpu_count())


class AnnotatedVideo:
    """Draws on each frame, and saves it to annotated.mp4 and its record to frames.jsonl.

    Frames wait here for LAG frames before they are drawn on, so the ball's place on a
    frame the detector skipped can be worked out from the detections on both sides of it.
    """

    def __init__(self, output_path, fps, detector_size, annotated_size, timings):
        self.size = annotated_size
        self.scale = annotated_size[0] / detector_size[0]
        self.timings = timings
        self.ball_path = BallPath(fps)
        self.waiting = deque()
        self.json_file = (output_path / "frames.jsonl").open("w", encoding="utf-8")
        self.writer = start_video_writer(output_path / "annotated.mp4", fps, *annotated_size)

    def add(self, frame, record):
        """Take the next frame, and draw the one that has now waited long enough."""
        t = time.perf_counter()
        if record["detector_ran"]:
            self.ball_path.add(record["frame_index"], record["detections"])
        t = add_time(self.timings, "tracking_and_shots", t)
        self.waiting.append((cv.resize(frame, self.size, interpolation=cv.INTER_LINEAR), record))
        add_time(self.timings, "drawing", t)
        if len(self.waiting) > LAG:
            self.draw(*self.waiting.popleft())

    def draw(self, frame, record):
        """Draw on a frame, send it to the video and save its line of frames.jsonl."""
        t = time.perf_counter()
        shot_result = record["shot_result"]
        ball = self.ball_path.ball(record["frame_index"])
        rim = shot_result["rim_center"]
        # A shot is in the air while the ball is above the rim line, and until its result is in.
        in_flight = shot_result["status"] == "TRACKING" or bool(ball and rim and ball[1] < rim[1])
        overlay.draw(
            frame, ball, self.ball_path.trail(record["frame_index"], ball, in_flight),
            shot_result, record["score"]["makes"], record["score"]["misses"], scale=self.scale,
        )
        t = add_time(self.timings, "drawing", t)
        self.writer.stdin.write(frame.data)
        t = add_time(self.timings, "video_write", t)
        line = json.dumps({**record, "ball": ball and [round(value, 1) for value in ball]})
        self.json_file.write(line + "\n")
        add_time(self.timings, "json_write", t)

    def finish(self):
        """Draw the frames that are still waiting."""
        while self.waiting:
            self.draw(*self.waiting.popleft())

    def close(self):
        """Save both files. True when ffmpeg could write the video."""
        t = time.perf_counter()
        self.json_file.close()
        # Closing its input tells ffmpeg there are no more frames. Then wait for it to finish the file.
        self.writer.stdin.close()
        written = self.writer.wait() == 0
        add_time(self.timings, "video_write", t)
        return written
