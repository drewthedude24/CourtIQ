import shutil
import sys
import time
import traceback
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from threading import Lock, Thread
from typing import Annotated
from uuid import uuid4

from fastapi import BackgroundTasks, Depends, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .accounts import current_user, router as accounts_router
from .database import (
    FORM_NUMBERS,
    create_session,
    delete_session,
    fail_interrupted_who_shots,
    get_form_trend,
    get_jump_shots,
    get_session,
    get_stats,
    initialize_database,
    list_sessions,
    mark_completed,
    mark_failed,
    mark_processing,
    name_player,
    retry_who_shot,
    save_shooters,
    save_shot,
    set_shooter,
    set_who_shot_status,
)
from .fatigue import fatigue_report


PROJECT_ROOT = Path(__file__).resolve().parents[1]
UPLOAD_ROOT = PROJECT_ROOT / "storage" / "uploads"
RESULT_ROOT = PROJECT_ROOT / "storage" / "results"
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
ALLOWED_EXTENSIONS = {".mov", ".mp4", ".m4v"}
MAX_UPLOAD_BYTES = 1_000_000_000
WEB_INFERENCE_SIZE = (1280, 720)
WEB_FULL_IMAGE_SIZE = 640
# Focus crops are about 300x430 pixels, so 448 runs them near their real size
# instead of blowing them up to 640, which cost more than the full frame.
WEB_FOCUS_IMAGE_SIZE = 448
WEB_CONFIDENCE_THRESHOLD = 0.12
# Sent with every video and picture. "private": no shared cache may keep it. "no-cache": the
# browser asks the server again before reusing its copy, so the login check runs every time,
# and the next person on the same browser never gets a copy the last one loaded.
PRIVATE_FILE = {"Cache-Control": "private, no-cache"}
# A live session whose phone has sent nothing for this long counts as stopped. Otherwise a
# phone that went away would keep its job waiting forever, and that job blocks every upload.
LIVE_SILENCE_S = 60

UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
RESULT_ROOT.mkdir(parents=True, exist_ok=True)
initialize_database()


@asynccontextmanager
async def lifespan(app):
    # Not at import time like the database setup, because the eval imports this file too.
    fail_interrupted_who_shots()
    yield


app = FastAPI(title="CourtIQ", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
app.include_router(accounts_router)

# Add `user: User` to a route and it answers 401 unless the browser is logged in.
User = Annotated[dict, Depends(current_user)]

vision_lock = Lock()
process_video = None
# How far each running job is, for the page's progress bar: session id -> stage, done, total.
# "detect" counts video frames, then "form" counts shots. In a pickup game "who_shot" counts the
# video frames it looks at. Kept in memory, since it only matters while the job runs and the job
# runs inside this same process.
progress = {}
# Each live session that is still recording or being read, also in memory:
# session id -> fps, the next piece number expected, stopped, and when the last piece came.
live = {}


def load_vision_processor():
    global process_video
    if process_video is None:
        vision_directory = str(PROJECT_ROOT / "vision")
        if vision_directory not in sys.path:
            sys.path.insert(0, vision_directory)
        import offline_runner

        # Keep the standalone defaults unchanged while the website uses the
        # higher-accuracy Output 6 profile.
        offline_runner.OFFLINE_INFERENCE_SIZE = WEB_INFERENCE_SIZE
        offline_runner.OFFLINE_YOLO_IMAGE_SIZE = WEB_FULL_IMAGE_SIZE
        offline_runner.OFFLINE_FOCUS_IMAGE_SIZE = WEB_FOCUS_IMAGE_SIZE
        offline_runner.OFFLINE_CONFIDENCE_THRESHOLD = WEB_CONFIDENCE_THRESHOLD
        offline_runner.yolo_detector.image_size = WEB_FULL_IMAGE_SIZE
        offline_runner.yolo_detector.focus_image_size = WEB_FOCUS_IMAGE_SIZE
        offline_runner.yolo_detector.conf = WEB_CONFIDENCE_THRESHOLD
        process_video = offline_runner.process_vid
    return process_video


def session_folder(root, user_id, session_id):
    """Each person's files live in their own folder: storage/uploads/<user id>/<session id>/."""
    return root / str(user_id) / session_id


def form_picture(session, shot_number, name):
    """Where a shot's picture for one form number is saved (vision/form_pictures.py)."""
    folder = session_folder(RESULT_ROOT, session["user_id"], session["id"])
    return folder / "form" / f"{shot_number}_{name}.jpg"


def player_picture(session, player_number, k):
    """Where picture k of a player in a pickup game is saved (vision/pickup/people.py)."""
    folder = session_folder(RESULT_ROOT, session["user_id"], session["id"])
    return folder / "players" / f"{player_number}_{k}.jpg"


def public_session(session):
    video_url = None
    if session["status"] == "COMPLETED" and session["output_path"]:
        video_url = f"/api/sessions/{session['id']}/video"

    return {
        "id": session["id"],
        "original_filename": session["original_filename"],
        "status": session["status"],
        "pickup": session["pickup"],
        "who_shot_status": session["who_shot_status"],
        "players": [
            {**player, "pictures": [
                f"/api/sessions/{session['id']}/players/{player['id']}/{k}.jpg"
                for k in range(3)
                if player_picture(session, player["number"], k).exists()
            ]}
            for player in session["players"]
        ],
        "makes": session["makes"],
        "misses": session["misses"],
        "created_at": session["created_at"],
        "completed_at": session["completed_at"],
        "error_message": session["error_message"],
        "video_url": video_url,
        # A number that wasn't measured has no picture, so it isn't listed.
        "shots": [
            {**shot, "pictures": {
                name: f"/api/sessions/{session['id']}/shots/{shot['shot_number']}/form/{name}.jpg"
                for name in FORM_NUMBERS
                if form_picture(session, shot["shot_number"], name).exists()
            }}
            for shot in session["shots"]
        ],
        "form": session["form"],
        "progress": progress.get(session["id"]),
    }


def run_processing_job(session_id, input_path, output_directory, **live_options):
    # live_options is empty for an upload. A live session passes fps, still_recording and on_shot.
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
        find_shooters = mark_completed(session_id, output_path.relative_to(PROJECT_ROOT), events)
    except Exception as error:
        traceback.print_exc()
        mark_failed(session_id, str(error))
        return
    finally:
        progress.pop(session_id, None)
    if find_shooters:
        run_who_shot_job(session_id, input_path, output_directory, [event["timestamp_s"] for event in events])


def run_who_shot_job(session_id, input_path, output_directory, shot_times):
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


def still_recording(session_id):
    """True while more pieces of this live session can come: it was not stopped, and the phone
    sent a piece in the last LIVE_SILENCE_S seconds. The detector asks this while it reads."""
    state = live.get(session_id)
    return (
        state is not None
        and not state["stopped"]
        and time.monotonic() - state["last_piece"] < LIVE_SILENCE_S
    )


def run_live_job(session_id, input_path, output_directory):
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


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/sessions", status_code=202)
async def upload_video(
    file: UploadFile, background_tasks: BackgroundTasks, user: User, pickup: Annotated[bool, Form()] = False
):
    original_filename = file.filename or "upload.mp4"
    extension = Path(original_filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Upload a .mov, .mp4, or .m4v video.",
        )

    session_id = uuid4().hex
    upload_directory = session_folder(UPLOAD_ROOT, user["id"], session_id)
    output_directory = session_folder(RESULT_ROOT, user["id"], session_id)
    upload_directory.mkdir(parents=True, exist_ok=False)
    output_directory.mkdir(parents=True, exist_ok=False)
    input_path = upload_directory / f"input{extension}"

    bytes_written = 0
    try:
        with input_path.open("wb") as destination:
            while chunk := await file.read(1024 * 1024):
                bytes_written += len(chunk)
                if bytes_written > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail="Video exceeds the temporary 1 GB upload limit.",
                    )
                destination.write(chunk)
    except Exception:
        shutil.rmtree(upload_directory, ignore_errors=True)
        shutil.rmtree(output_directory, ignore_errors=True)
        raise
    finally:
        await file.close()

    # Save paths relative to the project, so they still work when the project folder
    # lives somewhere else (/app inside Docker, a different folder on EC2).
    create_session(session_id, user["id"], original_filename, input_path.relative_to(PROJECT_ROOT), pickup)
    background_tasks.add_task(
        run_processing_job,
        session_id,
        input_path,
        output_directory,
    )
    return public_session(get_session(session_id, user["id"]))


class LiveSettings(BaseModel):
    fps: float
    mime_type: str  # what the phone's MediaRecorder records, like "video/webm;codecs=vp8"
    pickup: bool = False


@app.post("/api/live", status_code=201)
def start_live_session(settings: LiveSettings, user: User):
    # A live session: the phone records and posts the video in pieces while the detector reads it.
    if settings.mime_type.startswith("video/mp4"):
        extension = ".mp4"
    elif settings.mime_type.startswith("video/webm"):
        extension = ".webm"
    else:
        raise HTTPException(status_code=400, detail="Record the video as MP4 or WebM.")
    # A growing file's own frame rate can't be trusted, so the phone says it.
    if not 1 <= settings.fps <= 120:
        raise HTTPException(status_code=400, detail="fps must be between 1 and 120.")

    session_id = uuid4().hex
    upload_directory = session_folder(UPLOAD_ROOT, user["id"], session_id)
    upload_directory.mkdir(parents=True)
    session_folder(RESULT_ROOT, user["id"], session_id).mkdir(parents=True)
    input_path = upload_directory / f"input{extension}"
    input_path.touch()  # Empty for now. Each piece is added to its end.
    create_session(session_id, user["id"], "Live session", input_path.relative_to(PROJECT_ROOT), settings.pickup)
    live[session_id] = {"fps": settings.fps, "next": 0, "stopped": False, "last_piece": time.monotonic()}
    return public_session(get_session(session_id, user["id"]))


@app.post("/api/live/{session_id}/pieces/{n}")
async def add_live_piece(session_id: str, n: int, request: Request, user: User):
    # Piece n of the video is the whole request body. Pieces count from 0.
    piece = await request.body()
    # No await from here on, so two pieces can't both pass the checks before one is added.
    session = get_session(session_id, user["id"])
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    state = live.get(session_id)
    if state is None or not still_recording(session_id):
        raise HTTPException(status_code=409, detail="This live session is not recording.")
    if n > state["next"]:
        # A piece went missing on the way. The phone is told which one to send next.
        return JSONResponse({"next": state["next"]}, status_code=409)
    if n == state["next"]:
        input_path = PROJECT_ROOT / session["input_path"]
        if input_path.stat().st_size + len(piece) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Video exceeds the temporary 1 GB upload limit.")
        with input_path.open("ab") as video:
            video.write(piece)
        state["next"] += 1
        state["last_piece"] = time.monotonic()
        if n == 0:
            # The detector can only open the file once it holds the first piece. A plain thread,
            # not BackgroundTasks, because this job keeps running for the whole recording.
            # daemon: stopping the server doesn't wait for it.
            output_directory = session_folder(RESULT_ROOT, user["id"], session_id)
            Thread(target=run_live_job, args=(session_id, input_path, output_directory), daemon=True).start()
    # A piece that already came (the phone sent it again) changes nothing.
    return {"next": state["next"]}


@app.post("/api/live/{session_id}/stop")
async def stop_live_session(session_id: str, user: User):
    # No more pieces will come. The detector reads what is left, then the session completes.
    # async like the piece route, so both run on the same thread and a stop can never land
    # between a piece's checks and its write.
    session = get_session(session_id, user["id"])
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    state = live.get(session_id)
    if state is not None and state["next"] == 0:
        # Stopped before the first piece came, so no job ever started to finish the session.
        del live[session_id]
        mark_failed(session_id, "No video arrived.")
        session = get_session(session_id, user["id"])
    elif state is not None:  # None once the job has ended. Stopping again changes nothing.
        state["stopped"] = True
    return public_session(session)


@app.get("/api/sessions")
def sessions_list(user: User, month: str | None = None):
    # `month` looks like "2026-03". Without it, every session is listed.
    if month is None:
        return list_sessions(user["id"])
    try:
        first_day = date.fromisoformat(f"{month}-01")
    except ValueError:
        raise HTTPException(status_code=400, detail="month must look like 2026-03")
    return list_sessions(user["id"], month=first_day)


@app.get("/api/stats")
def stats(user: User):
    return get_stats(user["id"])


@app.get("/api/stats/form")
def form_trend(user: User):
    return get_form_trend(user["id"])


@app.get("/api/stats/fatigue")
def fatigue(user: User):
    # Fitted from this user's shots on every request, so a new session changes it right away.
    return fatigue_report(get_jump_shots(user["id"]))


@app.get("/api/sessions/{session_id}")
def session_status(session_id: str, user: User):
    session = get_session(session_id, user["id"])
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return public_session(session)


@app.delete("/api/sessions/{session_id}", status_code=204)
def remove_session(session_id: str, user: User):
    # The database check comes first, so only a real session id of this user (never
    # something like "../..", never someone else's) is used to build a folder path to delete.
    if not delete_session(session_id, user["id"]):
        raise HTTPException(status_code=404, detail="Session not found")
    shutil.rmtree(session_folder(UPLOAD_ROOT, user["id"], session_id), ignore_errors=True)
    shutil.rmtree(session_folder(RESULT_ROOT, user["id"], session_id), ignore_errors=True)


@app.post("/api/sessions/{session_id}/who-shot", status_code=202)
def run_who_shot_again(session_id: str, background_tasks: BackgroundTasks, user: User):
    if get_session(session_id, user["id"]) is None:
        raise HTTPException(status_code=404, detail="Session not found")
    if not retry_who_shot(session_id):
        raise HTTPException(status_code=409, detail="Only a pickup game where this failed can run it again.")
    session = get_session(session_id, user["id"])
    background_tasks.add_task(
        run_who_shot_job,
        session_id,
        PROJECT_ROOT / session["input_path"],
        session_folder(RESULT_ROOT, user["id"], session_id),
        [shot["timestamp_s"] for shot in session["shots"]],
    )
    return public_session(session)


def find_player(session, player_id):
    """The player with this id, or a 404 when there is no such session or it has no such player."""
    for player in session["players"] if session else []:
        if player["id"] == player_id:
            return player
    raise HTTPException(status_code=404, detail="Player not found")


def refuse_while_who_shot_runs(session):
    # The job replaces every player and shooter when it is done, so a change made now would be lost.
    if session["who_shot_status"] in ("QUEUED", "PROCESSING"):
        raise HTTPException(status_code=409, detail="Still working out who took each shot.")


class PlayerName(BaseModel):
    name: str


@app.put("/api/sessions/{session_id}/players/{player_id}")
def change_player_name(session_id: str, player_id: int, body: PlayerName, user: User):
    session = get_session(session_id, user["id"])
    find_player(session, player_id)
    refuse_while_who_shot_runs(session)
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Type a name.")
    name_player(session_id, player_id, name)
    return public_session(get_session(session_id, user["id"]))


@app.get("/api/sessions/{session_id}/players/{player_id}/{k}.jpg")
def player_picture_file(session_id: str, player_id: int, k: int, user: User):
    session = get_session(session_id, user["id"])
    path = player_picture(session, find_player(session, player_id)["number"], k)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Picture not found")
    return FileResponse(path, media_type="image/jpeg", headers=PRIVATE_FILE)


class Shooter(BaseModel):
    player_id: int | None  # None means not sure


@app.put("/api/sessions/{session_id}/shots/{shot_number}/shooter")
def change_shooter(session_id: str, shot_number: int, shooter: Shooter, user: User):
    # The user says who took a shot, when the app was not sure or got it wrong.
    session = get_session(session_id, user["id"])
    if session is None or shot_number not in [shot["shot_number"] for shot in session["shots"]]:
        raise HTTPException(status_code=404, detail="Shot not found")
    if shooter.player_id is not None:
        find_player(session, shooter.player_id)
    refuse_while_who_shot_runs(session)
    set_shooter(session_id, shot_number, shooter.player_id)
    return public_session(get_session(session_id, user["id"]))


@app.get("/api/sessions/{session_id}/video")
def session_video(session_id: str, user: User, download: bool = False):
    session = get_session(session_id, user["id"])
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    if session["status"] != "COMPLETED" or not session["output_path"]:
        raise HTTPException(status_code=409, detail="Video is not ready")

    output_path = PROJECT_ROOT / session["output_path"]
    if not output_path.exists():
        raise HTTPException(status_code=404, detail="Processed video file is missing")

    filename = f"courtiq-{session_id}.mp4" if download else None
    return FileResponse(output_path, media_type="video/mp4", filename=filename, headers=PRIVATE_FILE)


@app.get("/api/sessions/{session_id}/shots/{shot_number}/form/{name}.jpg")
def form_picture_file(session_id: str, shot_number: int, name: str, user: User):
    # Checking both first means only this user's real session and a real form number
    # (never something like "../..") are used to build the file path.
    session = get_session(session_id, user["id"])
    if name not in FORM_NUMBERS or session is None:
        raise HTTPException(status_code=404, detail="Picture not found")
    path = form_picture(session, shot_number, name)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Picture not found")
    return FileResponse(path, media_type="image/jpeg", headers=PRIVATE_FILE)


# The built React page (`npm run build`). Mounted last so the /api routes above match first.
# Skipped when there is no build, so `npm run dev` and the tests work without one.
if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
