"""The jobs that run the models on a video, and how far each one is."""
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from threading import Lock

from . import config
from .database import (
    mark_completed,
    mark_failed,
    mark_processing,
    save_shooters,
    save_shot,
    set_who_shot_status,
)


vision_lock = Lock()
# How far each running job is, for the page's progress bar: session id -> stage, done, total.
# "detect" counts video frames, then "form" counts shots. In a pickup game "who_shot" counts the
# video frames it looks at. Kept in memory, since it only matters while the job runs and the job
# runs inside this same process.
progress = {}
# Each live session that is still recording or being read, also in memory:
# session id -> fps, the next piece number expected, stopped, and when the last piece came.
live = {}


def load_vision_processor() -> Callable:
    """The detector. Loaded on first use, because loading the models is slow."""
    from vision.process_video import process_video

    return process_video


def run_processing_job(session_id: str, input_path: Path, output_directory: Path, **live_options) -> None:
    """Find the shots in a session's video and save them. In a pickup game, then find out who took them.

    live_options is empty for an upload. A live session passes fps, still_recording and on_shot.
    """
    def report(stage, done, total):
        progress[session_id] = {"stage": stage, "done": done, "total": total}

    try:
        processor = load_vision_processor()
        # The model objects are shared, so this temporary MVP handles one job at a time.
        with vision_lock:
            # Only now, so a job waiting behind another one still shows as QUEUED.
            mark_processing(session_id)
            events = processor(str(input_path), str(output_directory), on_progress=report, **live_options)
        output_path = Path(output_directory) / "annotated.mp4"
        if not output_path.exists():
            raise RuntimeError("Vision processing finished without creating annotated.mp4")
        find_shooters = mark_completed(session_id, output_path.relative_to(config.PROJECT_ROOT), events)
    except Exception as error:
        traceback.print_exc()
        mark_failed(session_id, str(error))
        return
    finally:
        progress.pop(session_id, None)
    if find_shooters:
        run_who_shot_job(session_id, input_path, output_directory, [event["timestamp_s"] for event in events])


def run_who_shot_job(session_id: str, input_path: Path, output_directory: Path, shot_times: list[float]) -> None:
    """Find out who took every shot of a pickup game. If it fails, the shots and the video stay."""
    def report(done, total):
        progress[session_id] = {"stage": "who_shot", "done": done, "total": total}

    try:
        # Only a pickup game needs these.
        import cv2 as cv
        from vision.pickup import pipeline

        # The annotated video was written at the rate the shot finder used. The uploaded one's own
        # rate can be wrong (browser recordings).
        fps = cv.VideoCapture(str(output_directory / "annotated.mp4")).get(cv.CAP_PROP_FPS)
        with vision_lock:
            # Only now, so a job waiting behind another one still shows as QUEUED.
            set_who_shot_status(session_id, "PROCESSING")
            shooters = pipeline.shooters_in_video(input_path, fps, shot_times, output_directory, on_progress=report)
        save_shooters(session_id, shooters)
    except Exception as error:
        traceback.print_exc()
        set_who_shot_status(session_id, "FAILED", str(error))
    finally:
        progress.pop(session_id, None)


def still_recording(session_id: str) -> bool:
    """True while more pieces of this live session can come: it was not stopped, and the phone
    sent a piece in the last LIVE_SILENCE_S seconds. The detector asks this while it reads."""
    state = live.get(session_id)
    return (
        state is not None
        and not state["stopped"]
        and time.monotonic() - state["last_piece"] < config.LIVE_SILENCE_S
    )


def run_live_job(session_id: str, input_path: Path, output_directory: Path) -> None:
    """Like run_processing_job, for a video that is still being recorded. Saves each shot as it is found."""
    def on_shot(event):
        # makes + misses counts the shots decided so far, this one included, so it is the same
        # 1, 2, 3 number that mark_completed and the form pictures give this shot.
        save_shot(session_id, event["makes"] + event["misses"], event)

    try:
        run_processing_job(
            session_id, input_path, output_directory, fps=live[session_id]["fps"],
            still_recording=lambda: still_recording(session_id), on_shot=on_shot,
        )
    finally:
        del live[session_id]
