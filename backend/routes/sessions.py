"""Upload a video, and list, read and delete sessions and their files."""
import shutil
from datetime import date
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .. import config
from ..database import FORM_NUMBERS, create_session, delete_session, get_session, list_sessions
from ..files import PRIVATE_FILE, form_picture, player_picture, session_folder
from ..jobs import progress, run_processing_job
from .accounts import User


router = APIRouter()


def public_session(session: dict) -> dict:
    """A session the way the page gets it, with addresses for its video and pictures."""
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


@router.post("/api/sessions", status_code=202)
async def upload_video(
    file: UploadFile, background_tasks: BackgroundTasks, user: User, pickup: Annotated[bool, Form()] = False
):
    original_filename = file.filename or "upload.mp4"
    extension = Path(original_filename).suffix.lower()
    if extension not in config.ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Upload a .mov, .mp4, or .m4v video.",
        )

    session_id = uuid4().hex
    upload_directory = session_folder(config.UPLOAD_ROOT, user["id"], session_id)
    output_directory = session_folder(config.RESULT_ROOT, user["id"], session_id)
    upload_directory.mkdir(parents=True, exist_ok=False)
    output_directory.mkdir(parents=True, exist_ok=False)
    input_path = upload_directory / f"input{extension}"

    bytes_written = 0
    try:
        with input_path.open("wb") as destination:
            while chunk := await file.read(1024 * 1024):
                bytes_written += len(chunk)
                if bytes_written > config.MAX_UPLOAD_BYTES:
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
    create_session(session_id, user["id"], original_filename, input_path.relative_to(config.PROJECT_ROOT), pickup)
    background_tasks.add_task(
        run_processing_job,
        session_id,
        input_path,
        output_directory,
    )
    return public_session(get_session(session_id, user["id"]))


@router.get("/api/sessions")
def sessions_list(user: User, month: str | None = None):
    # `month` looks like "2026-03". Without it, every session is listed.
    if month is None:
        return list_sessions(user["id"])
    try:
        first_day = date.fromisoformat(f"{month}-01")
    except ValueError:
        raise HTTPException(status_code=400, detail="month must look like 2026-03")
    return list_sessions(user["id"], month=first_day)


@router.get("/api/sessions/{session_id}")
def session_status(session_id: str, user: User):
    session = get_session(session_id, user["id"])
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return public_session(session)


@router.delete("/api/sessions/{session_id}", status_code=204)
def remove_session(session_id: str, user: User):
    # The database check comes first, so only a real session id of this user (never
    # something like "../..", never someone else's) is used to build a folder path to delete.
    if not delete_session(session_id, user["id"]):
        raise HTTPException(status_code=404, detail="Session not found")
    shutil.rmtree(session_folder(config.UPLOAD_ROOT, user["id"], session_id), ignore_errors=True)
    shutil.rmtree(session_folder(config.RESULT_ROOT, user["id"], session_id), ignore_errors=True)


@router.get("/api/sessions/{session_id}/video")
def session_video(session_id: str, user: User, download: bool = False):
    session = get_session(session_id, user["id"])
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    if session["status"] != "COMPLETED" or not session["output_path"]:
        raise HTTPException(status_code=409, detail="Video is not ready")

    output_path = config.PROJECT_ROOT / session["output_path"]
    if not output_path.exists():
        raise HTTPException(status_code=404, detail="Processed video file is missing")

    filename = f"courtiq-{session_id}.mp4" if download else None
    return FileResponse(output_path, media_type="video/mp4", filename=filename, headers=PRIVATE_FILE)


@router.get("/api/sessions/{session_id}/shots/{shot_number}/form/{name}.jpg")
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
