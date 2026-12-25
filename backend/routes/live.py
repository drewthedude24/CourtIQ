"""A live session: the phone records and posts the video in pieces while the detector reads it."""
import time
from threading import Thread
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .. import config
from ..database import create_session, get_session, mark_failed
from ..files import session_folder
from ..jobs import live, run_live_job, still_recording
from .accounts import User
from .sessions import public_session


router = APIRouter()


class LiveSettings(BaseModel):
    fps: float
    mime_type: str  # what the phone's MediaRecorder records, like "video/webm;codecs=vp8"
    pickup: bool = False


@router.post("/api/live", status_code=201)
def start_live_session(settings: LiveSettings, user: User):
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
    upload_directory = session_folder(config.UPLOAD_ROOT, user["id"], session_id)
    upload_directory.mkdir(parents=True)
    session_folder(config.RESULT_ROOT, user["id"], session_id).mkdir(parents=True)
    input_path = upload_directory / f"input{extension}"
    input_path.touch()  # Empty for now. Each piece is added to its end.
    create_session(session_id, user["id"], "Live session", input_path.relative_to(config.PROJECT_ROOT), settings.pickup)
    live[session_id] = {"fps": settings.fps, "next": 0, "stopped": False, "last_piece": time.monotonic()}
    return public_session(get_session(session_id, user["id"]))


@router.post("/api/live/{session_id}/pieces/{n}")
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
        input_path = config.PROJECT_ROOT / session["input_path"]
        if input_path.stat().st_size + len(piece) > config.MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Video exceeds the temporary 1 GB upload limit.")
        with input_path.open("ab") as video:
            video.write(piece)
        state["next"] += 1
        state["last_piece"] = time.monotonic()
        if n == 0:
            # The detector can only open the file once it holds the first piece. A plain thread,
            # not BackgroundTasks, because this job keeps running for the whole recording.
            # daemon: stopping the server doesn't wait for it.
            output_directory = session_folder(config.RESULT_ROOT, user["id"], session_id)
            Thread(target=run_live_job, args=(session_id, input_path, output_directory), daemon=True).start()
    # A piece that already came (the phone sent it again) changes nothing.
    return {"next": state["next"]}


@router.post("/api/live/{session_id}/stop")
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
