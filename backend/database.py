from datetime import date
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from .config import DATABASE_URL


SCHEMA_PATH = Path(__file__).resolve().parents[1] / "db" / "schema.sql"


# The form numbers measured on each shot (vision/form/shot_form.py). Each is a column of `shots`.
FORM_NUMBERS = ("knee_bend_deg", "elbow_bend_deg", "arm_angle_deg", "jump", "flight_time_s")


# For a group of shots: how many there are, then for each form number its average, its spread
# (how much it changes from shot to shot) and how many shots it was measured on.
FORM_AGGREGATES = """
    count(*)                    AS shots,
    avg(knee_bend_deg)          AS knee_bend_deg,
    stddev_samp(knee_bend_deg)  AS knee_bend_deg_spread,
    count(knee_bend_deg)        AS knee_bend_deg_shots,
    avg(elbow_bend_deg)         AS elbow_bend_deg,
    stddev_samp(elbow_bend_deg) AS elbow_bend_deg_spread,
    count(elbow_bend_deg)       AS elbow_bend_deg_shots,
    avg(arm_angle_deg)          AS arm_angle_deg,
    stddev_samp(arm_angle_deg)  AS arm_angle_deg_spread,
    count(arm_angle_deg)        AS arm_angle_deg_shots,
    avg(jump)                   AS jump,
    stddev_samp(jump)           AS jump_spread,
    count(jump)                 AS jump_shots,
    avg(flight_time_s)          AS flight_time_s,
    stddev_samp(flight_time_s)  AS flight_time_s_spread,
    count(flight_time_s)        AS flight_time_s_shots
"""


def connect() -> psycopg.Connection:
    """A connection to the database. Leaving a `with connect()` block commits, or rolls back on an error."""
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def initialize_database() -> None:
    with connect() as connection:
        connection.execute(SCHEMA_PATH.read_text())


def get_or_create_user(email: str) -> int:
    """The id of the account with this email, made first if it's a new email."""
    with connect() as connection:
        connection.execute(
            "INSERT INTO users (email) VALUES (%s) ON CONFLICT (email) DO NOTHING", (email,)
        )
        return connection.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()["id"]


def get_user_by_email(email: str) -> dict | None:
    with connect() as connection:
        return connection.execute("SELECT id, email FROM users WHERE email = %s", (email,)).fetchone()


def create_login(user_id: int, token_hash: str, days: int) -> None:
    """Remember a login for this many days. Only the hash of its token is saved."""
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO login_sessions (token_hash, user_id, expires_at)
            VALUES (%s, %s, now() + make_interval(days => %s))
            """,
            (token_hash, user_id, days),
        )


def get_login_user(token_hash: str) -> dict | None:
    """The user a browser's login belongs to, or None if it was never made, has expired,
    or was logged out."""
    with connect() as connection:
        return connection.execute(
            """
            SELECT users.id, users.email
            FROM login_sessions
            JOIN users ON users.id = login_sessions.user_id
            WHERE login_sessions.token_hash = %s AND login_sessions.expires_at > now()
            """,
            (token_hash,),
        ).fetchone()


def delete_login(token_hash: str) -> None:
    with connect() as connection:
        connection.execute("DELETE FROM login_sessions WHERE token_hash = %s", (token_hash,))


def create_session(
    session_id: str, user_id: int, original_filename: str, input_path: str | Path, pickup: bool = False
) -> None:
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO sessions (id, user_id, original_filename, input_path, pickup, status)
            VALUES (%s, %s, %s, %s, %s, 'QUEUED')
            """,
            (session_id, user_id, original_filename, str(input_path), pickup),
        )


def mark_processing(session_id: str) -> None:
    with connect() as connection:
        connection.execute(
            "UPDATE sessions SET status = 'PROCESSING', error_message = NULL WHERE id = %s",
            (session_id,),
        )


def mark_completed(session_id: str, output_path: str | Path, events: list[dict]) -> bool:
    """Save the shots and mark the session done. A pickup game with shots goes straight on to who-shot:
    True when this is one."""
    with connect() as connection:
        connection.execute("DELETE FROM shots WHERE session_id = %s", (session_id,))
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO shots (session_id, shot_number, result, timestamp_s, reason,
                                   knee_bend_deg, elbow_bend_deg, arm_angle_deg, jump, flight_time_s)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        session_id,
                        index,
                        event["result"],
                        float(event["timestamp_s"]),
                        event.get("reason"),
                        # A number the detector could not measure is None, which is saved as NULL.
                        *(event.get("form", {}).get(name) for name in FORM_NUMBERS),
                    )
                    for index, event in enumerate(events, start=1)
                ],
            )
        session = connection.execute(
            """
            UPDATE sessions
            SET status = 'COMPLETED', output_path = %s, completed_at = now(),
                error_message = NULL,
                who_shot_status = CASE WHEN pickup AND %s THEN 'QUEUED' END
            WHERE id = %s
            RETURNING who_shot_status
            """,
            (str(output_path), len(events) > 0, session_id),
        ).fetchone()
        connection.execute("REFRESH MATERIALIZED VIEW monthly_stats")
    # There is no session when the user deleted it while it was running.
    return session is not None and session["who_shot_status"] == "QUEUED"


def save_shot(session_id: str, shot_number: int, event: dict) -> None:
    """A live session saves each shot as soon as the detector decides it, so the page shows it
    while the session goes on. The detector reports a shot twice: first without form numbers,
    then the same shot with them, so the second time only the form numbers are filled in.
    mark_completed still rewrites every shot at the end."""
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO shots (session_id, shot_number, result, timestamp_s, reason,
                               knee_bend_deg, elbow_bend_deg, arm_angle_deg, jump, flight_time_s)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (session_id, shot_number) DO UPDATE
            SET knee_bend_deg = EXCLUDED.knee_bend_deg, elbow_bend_deg = EXCLUDED.elbow_bend_deg,
                arm_angle_deg = EXCLUDED.arm_angle_deg, jump = EXCLUDED.jump,
                flight_time_s = EXCLUDED.flight_time_s
            """,
            (
                session_id,
                shot_number,
                event["result"],
                float(event["timestamp_s"]),
                event.get("reason"),
                *(event.get("form", {}).get(name) for name in FORM_NUMBERS),
            ),
        )


def mark_failed(session_id: str, error_message: str) -> None:
    with connect() as connection:
        connection.execute(
            """
            UPDATE sessions
            SET status = 'FAILED', error_message = %s, completed_at = now()
            WHERE id = %s
            """,
            (error_message, session_id),
        )


def retry_who_shot(session_id: str) -> bool:
    """Queue a who-shot job that failed. False when it did not fail, or was queued again already."""
    with connect() as connection:
        queued = connection.execute(
            """
            UPDATE sessions
            SET who_shot_status = 'QUEUED', error_message = NULL
            WHERE id = %s AND who_shot_status = 'FAILED'
            RETURNING id
            """,
            (session_id,),
        ).fetchone()
    return queued is not None


def fail_interrupted_who_shots() -> None:
    """Called when the app starts. A who-shot job runs inside the app, so none can be running yet."""
    with connect() as connection:
        connection.execute(
            """
            UPDATE sessions
            SET who_shot_status = 'FAILED',
                error_message = 'The server restarted before this was finished. Run it again.'
            WHERE who_shot_status IN ('QUEUED', 'PROCESSING')
            """
        )


def set_who_shot_status(session_id: str, status: str, error_message: str | None = None) -> None:
    with connect() as connection:
        connection.execute(
            "UPDATE sessions SET who_shot_status = %s, error_message = %s WHERE id = %s",
            (status, error_message, session_id),
        )


def save_shooters(session_id: str, shooters: list[int | None]) -> None:
    """Save who took each shot. shooters: one player number per shot, in shot order. None means not sure."""
    with connect() as connection:
        # Clears who took each shot too (ON DELETE SET NULL).
        connection.execute("DELETE FROM players WHERE session_id = %s", (session_id,))
        with connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO players (session_id, number) VALUES (%s, %s)",
                [(session_id, number) for number in sorted(set(shooters) - {None})],
            )
            cursor.executemany(
                """
                UPDATE shots SET player_id = players.id
                FROM players
                WHERE players.session_id = shots.session_id AND players.number = %s
                  AND shots.session_id = %s AND shots.shot_number = %s
                """,
                [(number, session_id, shot_number) for shot_number, number in enumerate(shooters, start=1)],
            )
        connection.execute(
            "UPDATE sessions SET who_shot_status = 'COMPLETED', error_message = NULL WHERE id = %s", (session_id,)
        )


def name_player(session_id: str, player_id: int, name: str) -> None:
    """Name a player. Two players with the same name are one person who was found twice,
    so their shots are put together."""
    with connect() as connection:
        # Two names saved at the same moment take turns, so the second one sees the first.
        connection.execute("SELECT FROM sessions WHERE id = %s FOR UPDATE", (session_id,))
        same = connection.execute(
            "SELECT id FROM players WHERE session_id = %s AND id <> %s AND lower(name) = lower(%s)",
            (session_id, player_id, name),
        ).fetchone()
        if same is None:
            connection.execute("UPDATE players SET name = %s WHERE id = %s", (name, player_id))
        else:
            connection.execute("UPDATE shots SET player_id = %s WHERE player_id = %s", (same["id"], player_id))
            connection.execute("DELETE FROM players WHERE id = %s", (player_id,))


def set_shooter(session_id: str, shot_number: int, player_id: int | None) -> None:
    with connect() as connection:
        connection.execute(
            "UPDATE shots SET player_id = %s WHERE session_id = %s AND shot_number = %s",
            (player_id, session_id, shot_number),
        )


def delete_session(session_id: str, user_id: int) -> bool:
    """Delete a session. Its shots and players go too: their foreign keys have ON DELETE CASCADE (db/schema.sql).
    Returns False when this user has no such session."""
    with connect() as connection:
        deleted = connection.execute(
            "DELETE FROM sessions WHERE id = %s AND user_id = %s RETURNING id",
            (session_id, user_id),
        ).fetchone()
        connection.execute("REFRESH MATERIALIZED VIEW monthly_stats")
    return deleted is not None


def get_session(session_id: str, user_id: int) -> dict | None:
    """A session with its shots, players and form averages. None when this user has no such session,
    even if someone else does."""
    with connect() as connection:
        session = connection.execute(
            """
            SELECT sessions.*,
                   count(shots.id) FILTER (WHERE shots.result = 'MAKE') AS makes,
                   count(shots.id) FILTER (WHERE shots.result = 'MISS') AS misses
            FROM sessions
            LEFT JOIN shots ON shots.session_id = sessions.id
            WHERE sessions.id = %s AND sessions.user_id = %s
            GROUP BY sessions.id
            """,
            (session_id, user_id),
        ).fetchone()
        if session is None:
            return None

        session["shots"] = connection.execute(
            """
            SELECT shot_number, result, timestamp_s, reason, player_id,
                   knee_bend_deg, elbow_bend_deg, arm_angle_deg, jump, flight_time_s
            FROM shots
            WHERE session_id = %s
            ORDER BY shot_number
            """,
            (session_id,),
        ).fetchall()

        # The box score.
        session["players"] = connection.execute(
            """
            SELECT players.id, players.number, players.name,
                   count(*) FILTER (WHERE shots.result = 'MAKE') AS makes,
                   count(*) FILTER (WHERE shots.result = 'MISS') AS misses,
                   round(100.0 * count(*) FILTER (WHERE shots.result = 'MAKE')
                         / nullif(count(shots.id), 0), 1)::float AS shooting_pct
            FROM players
            LEFT JOIN shots ON shots.player_id = players.id AND shots.session_id = players.session_id
            WHERE players.session_id = %s
            GROUP BY players.id
            ORDER BY players.number
            """,
            (session_id,),
        ).fetchall()

        # The average and the spread (how much it changes from shot to shot) of each form
        # number: one row for makes, one for misses, and ROLLUP adds one for all shots.
        rows = connection.execute(
            f"""
            SELECT result, {FORM_AGGREGATES}
            FROM shots
            WHERE session_id = %s
            GROUP BY ROLLUP (result)
            """,
            (session_id,),
        ).fetchall()

    # The ROLLUP row's result is NULL. A session with no makes has no MAKE row.
    by_result = {row.pop("result"): row for row in rows}
    session["form"] = {
        "makes": by_result.get("MAKE"),
        "misses": by_result.get("MISS"),
        "all": by_result[None],
    }
    return session


def list_sessions(user_id: int, month: date | None = None) -> list[dict]:
    """A user's sessions, newest first. `month` is the first day of a month (a date), or None for every session."""
    # Counting shots.result, not shots.id, lets Postgres read only the
    # shots (session_id, result) index (see docs/query-optimization.md).
    with connect() as connection:
        return connection.execute(
            """
            SELECT sessions.id, sessions.original_filename, sessions.status,
                   sessions.created_at, sessions.pickup,
                   count(shots.result) FILTER (WHERE shots.result = 'MAKE') AS makes,
                   count(shots.result) FILTER (WHERE shots.result = 'MISS') AS misses,
                   round(100.0 * count(shots.result) FILTER (WHERE shots.result = 'MAKE')
                         / nullif(count(shots.result), 0), 1)::float AS shooting_pct
            FROM sessions
            LEFT JOIN shots ON shots.session_id = sessions.id
            WHERE sessions.user_id = %(user_id)s
              AND (%(month)s::date IS NULL
                   OR (sessions.created_at >= %(month)s::date
                       AND sessions.created_at < %(month)s::date + interval '1 month'))
            GROUP BY sessions.id
            ORDER BY sessions.created_at DESC
            """,
            {"user_id": user_id, "month": month},
        ).fetchall()


def get_form_trend(user_id: int) -> list[dict]:
    """Each session's average form numbers, oldest first, to see them change over time.
    Without pickup games, since other people took those shots.
    The spread says how much a number changed from shot to shot inside the session, so a
    gap between two sessions can be compared with it."""
    with connect() as connection:
        return connection.execute(
            f"""
            SELECT sessions.id, sessions.original_filename, sessions.created_at,
                   round(100.0 * count(*) FILTER (WHERE shots.result = 'MAKE') / count(*), 1)::float
                       AS shooting_pct,
                   {FORM_AGGREGATES}
            FROM sessions
            JOIN shots ON shots.session_id = sessions.id
            WHERE sessions.user_id = %s AND NOT sessions.pickup
            GROUP BY sessions.id
            -- Every measured shot has a flight time, so this leaves out sessions
            -- that were processed before form was measured.
            HAVING count(shots.flight_time_s) > 0
            ORDER BY sessions.created_at
            """,
            (user_id,),
        ).fetchall()


def get_jump_shots(user_id: int) -> list[dict]:
    """Every shot of every finished session, oldest session first and in the order the shots
    were taken. backend/fatigue.py fits its model from these rows. Without pickup games, since
    other people took those shots."""
    with connect() as connection:
        return connection.execute(
            """
            SELECT sessions.id AS session_id, sessions.original_filename, sessions.created_at,
                   shots.shot_number, shots.jump, shots.result
            FROM sessions
            JOIN shots ON shots.session_id = sessions.id
            WHERE sessions.user_id = %s AND NOT sessions.pickup
            ORDER BY sessions.created_at, shots.shot_number
            """,
            (user_id,),
        ).fetchall()


def get_stats(user_id: int) -> dict:
    """A user's makes, misses and shooting percentage for each month, and for all months together."""
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT month,
                   coalesce(sum(makes), 0)::int AS makes,
                   coalesce(sum(misses), 0)::int AS misses,
                   round(100.0 * sum(makes) / nullif(sum(makes + misses), 0), 1)::float
                       AS shooting_pct
            FROM monthly_stats
            WHERE user_id = %s
            GROUP BY ROLLUP (month)
            ORDER BY month NULLS LAST
            """,
            (user_id,),
        ).fetchall()

    # ROLLUP adds one extra row for all months together. Its month is NULL, so it sorts last.
    overall = rows.pop()
    del overall["month"]
    return {"overall": overall, "months": rows}
