"""Where each session's files are saved."""
from pathlib import Path

from . import config


# Sent with every video and picture. "private": no shared cache may keep it. "no-cache": the
# browser asks the server again before reusing its copy, so the login check runs every time,
# and the next person on the same browser never gets a copy the last one loaded.
PRIVATE_FILE = {"Cache-Control": "private, no-cache"}


def session_folder(root: Path, user_id: int, session_id: str) -> Path:
    """Each person's files live in their own folder: storage/uploads/<user id>/<session id>/."""
    return root / str(user_id) / session_id


def form_picture(session: dict, shot_number: int, name: str) -> Path:
    """Where a shot's picture for one form number is saved (vision/form/form_pictures.py)."""
    folder = session_folder(config.RESULT_ROOT, session["user_id"], session["id"])
    return folder / "form" / f"{shot_number}_{name}.jpg"


def player_picture(session: dict, player_number: int, k: int) -> Path:
    """Where picture k of a player in a pickup game is saved (vision/pickup/people.py)."""
    folder = session_folder(config.RESULT_ROOT, session["user_id"], session["id"])
    return folder / "players" / f"{player_number}_{k}.jpg"
