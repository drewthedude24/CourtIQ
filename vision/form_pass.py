import json
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from vision.detection.rim_shot_detector import MAX_WATCH_S
from vision.detection.yolo_detector import YoloDetector
from vision.form.form_pictures import save_pictures
from vision.form.pose_model import PoseModel
from vision.form.shot_form import FORM_WINDOW_S, IN_THE_AIR_S, ball_and_hoop, ball_in_hand, measure
from vision.video.video_reader import VideoReader


class FormPass:
    """Measure the shooter's form on each shot, in a second thread, while the detector keeps going.

    A shot is only known once the ball reaches the rim, about a second after the release. So the
    last few seconds of frames are kept in memory, and when a shot is found the thread gets the
    frames before it. The pose model runs on just those.
    The one thread takes the shots in turn, so the pose model sees the frames in time order
    (it follows the person from frame to frame).

    The form numbers need the ball on every frame up to the release, so this pass also runs
    the ball detector on the frames the main loop skipped. Once the ball is in the air the
    shooter's part is over, and the rest of the frames are not looked at.
    """

    def __init__(
        self, video: VideoReader, fps: float, yolo_detector: YoloDetector, output_path: Path,
        on_shot: Callable[[dict], None],
    ):
        self.video = video     # only used to turn a kept frame into a picture
        self.yolo_detector = yolo_detector
        self.output_path = output_path
        self.on_shot = on_shot  # told about each shot once its form is measured
        self.thread = ThreadPoolExecutor(max_workers=1)
        self.shots = []        # one entry per shot handed to the thread
        self.pose_model = None
        self.next_index = 0    # frames before this one were already looked at for an earlier shot
        self.pose_frames = []  # the frames before each shot, with their joints
        self.seconds = 0.0
        self.frame_notes = []  # each frame's time, balls and hoop
        # The newest frames as (frame index, frame as read from the video), oldest first. A shot is decided
        # at most MAX_WATCH_S after the ball reaches the rim, and its form is read on the FORM_WINDOW_S before.
        self.recent_frames = deque(maxlen=round(fps * (FORM_WINDOW_S + MAX_WATCH_S + 0.5)))

    def add_frame(self, yuv: bytes, note: dict) -> None:
        """Remember a frame. The main loop calls this for every frame, in order."""
        self.recent_frames.append((len(self.frame_notes), yuv))
        self.frame_notes.append(note)

    def add_shot(self, event: dict) -> None:
        """Hand a shot to the thread, with the frames before it."""
        # A waiting shot holds its frames in memory (about 100 MB), so at most one may wait.
        if len(self.shots) >= 2:
            self.shots[-2].result()
        first_s, last_s = event["timestamp_s"] - FORM_WINDOW_S, event["timestamp_s"]
        frames = [
            (index, yuv) for index, yuv in self.recent_frames
            if first_s <= self.frame_notes[index]["t"] <= last_s
        ]
        shot_number = len(self.shots) + 1
        self.shots.append(self.thread.submit(self.measure_shot, event, shot_number, frames))

    def measure_shot(self, event, shot_number, frames):
        """Runs in the thread: find the joints in the frames, then measure the form and save its pictures."""
        start = time.perf_counter()
        if self.pose_model is None:
            self.pose_model = PoseModel()
            self.pose_file = (self.output_path / "pose.jsonl").open("w", encoding="utf-8")
        first_s, last_s = event["timestamp_s"] - FORM_WINDOW_S, event["timestamp_s"]
        last_held_s, in_the_air = first_s, False
        for index, yuv in frames:
            if index < self.next_index:
                continue
            self.next_index = index + 1
            note = self.frame_notes[index]
            points, world = {}, {}
            if not in_the_air:
                frame = self.video.picture(yuv)
                if not note["detected"]:
                    note.update(ball_and_hoop(self.yolo_detector.detect_full_frame(frame)))
                points, world = self.pose_model.keypoints(frame, note["t"])
            self.pose_frames.append(dict(note, index=index, points=points, world=world))
            # The balls and hoop are saved too: on a frame the main loop skipped they are only known here.
            self.pose_file.write(json.dumps({
                "frame_index": index, "points": points, "world": world,
                "balls": note["balls"], "hoop": note["hoop"],
            }) + "\n")
            if ball_in_hand(self.pose_frames[-1]):
                last_held_s = note["t"]
            # The ball is above the rim line and has been out of the hands for a moment.
            in_the_air = in_the_air or (
                note["t"] - last_held_s > IN_THE_AIR_S
                and note["rim"] is not None
                and any(y < note["rim"][1] for _, y, _ in note["balls"])
            )
        measured = [frame for frame in self.pose_frames if first_s <= frame["t"] <= last_s]
        event["form"] = measure(measured, last_s)
        # The pictures of where each number was read, drawn from the frames still in memory.
        read_at = set(event["form"].get("seen_at", {}).values())
        images = {
            index: self.video.picture(yuv) for index, yuv in frames
            if self.frame_notes[index]["t"] in read_at
        }
        save_pictures(shot_number, event["form"], measured, images, self.output_path / "form")
        self.seconds += time.perf_counter() - start
        self.on_shot(event)  # after the pictures, so they are on disk by the time it hears

    def finish(self, on_progress: Callable[[str, int, int], None]) -> None:
        """Wait for every shot."""
        for done, shot in enumerate(self.shots, start=1):
            shot.result()  # Also raises here anything that went wrong in the thread.
            on_progress("form", done, len(self.shots))
        self.thread.shutdown()
        if self.pose_model is not None:
            self.pose_file.close()
            self.pose_model.close()
