"""Pickup games: who took each shot, and the players' names and pictures."""
from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .. import config
from ..database import get_session, name_player, retry_who_shot, set_shooter
from ..files import PRIVATE_FILE, player_picture, session_folder
from ..jobs import run_who_shot_job
from .accounts import User
from .sessions import public_session


router = APIRouter()


@router.post("/api/sessions/{session_id}/who-shot", status_code=202)
def run_who_shot_again(session_id: str, background_tasks: BackgroundTasks, user: User):
    if get_session(session_id, user["id"]) is None:
        raise HTTPException(status_code=404, detail="Session not found")
    if not retry_who_shot(session_id):
        raise HTTPException(status_code=409, detail="Only a pickup game where this failed can run it again.")
    session = get_session(session_id, user["id"])
    background_tasks.add_task(
        run_who_shot_job,
        session_id,
        config.PROJECT_ROOT / session["input_path"],
        session_folder(config.RESULT_ROOT, user["id"], session_id),
        [shot["timestamp_s"] for shot in session["shots"]],
    )
    return public_session(session)


def find_player(session: dict | None, player_id: int) -> dict:
    """The player with this id, or a 404 when there is no such session or it has no such player."""
    for player in session["players"] if session else []:
        if player["id"] == player_id:
            return player
    raise HTTPException(status_code=404, detail="Player not found")


def refuse_while_who_shot_runs(session: dict) -> None:
    """Answer 409 while the who-shot job runs. It replaces every player and shooter when it is done,
    so a change made now would be lost."""
    if session["who_shot_status"] in ("QUEUED", "PROCESSING"):
        raise HTTPException(status_code=409, detail="Still working out who took each shot.")


class PlayerName(BaseModel):
    name: str


@router.put("/api/sessions/{session_id}/players/{player_id}")
def change_player_name(session_id: str, player_id: int, body: PlayerName, user: User):
    session = get_session(session_id, user["id"])
    find_player(session, player_id)
    refuse_while_who_shot_runs(session)
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Type a name.")
    name_player(session_id, player_id, name)
    return public_session(get_session(session_id, user["id"]))


@router.get("/api/sessions/{session_id}/players/{player_id}/{k}.jpg")
def player_picture_file(session_id: str, player_id: int, k: int, user: User):
    session = get_session(session_id, user["id"])
    path = player_picture(session, find_player(session, player_id)["number"], k)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Picture not found")
    return FileResponse(path, media_type="image/jpeg", headers=PRIVATE_FILE)


class Shooter(BaseModel):
    player_id: int | None  # None means not sure


@router.put("/api/sessions/{session_id}/shots/{shot_number}/shooter")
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
