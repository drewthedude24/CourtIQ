"""A user's numbers over all their sessions."""
from fastapi import APIRouter

from ..database import get_form_trend, get_jump_shots, get_stats
from ..fatigue import fatigue_report
from .accounts import User


router = APIRouter()


@router.get("/api/stats")
def stats(user: User):
    return get_stats(user["id"])


@router.get("/api/stats/form")
def form_trend(user: User):
    return get_form_trend(user["id"])


@router.get("/api/stats/fatigue")
def fatigue(user: User):
    # Fitted from this user's shots on every request, so a new session changes it right away.
    return fatigue_report(get_jump_shots(user["id"]))
