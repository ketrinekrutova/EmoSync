import secrets
import string
from datetime import datetime
from typing import Optional

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    code TEXT NOT NULL UNIQUE,
    admin_id INTEGER NOT NULL,
    survey_time TEXT NOT NULL DEFAULT '17:00',
    created_at TEXT NOT NULL
);

-- A person can belong to several teams (as admin of one, member of another, etc).
CREATE TABLE IF NOT EXISTS memberships (
    tg_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL REFERENCES teams(id),
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('member', 'admin')),
    created_at TEXT NOT NULL,
    PRIMARY KEY (tg_id, team_id)
);

-- Which team a person's reply-menu / /start hub currently operates on.
CREATE TABLE IF NOT EXISTS active_team (
    tg_id INTEGER PRIMARY KEY,
    team_id INTEGER NOT NULL REFERENCES teams(id)
);

CREATE TABLE IF NOT EXISTS responses (
    user_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    mood INTEGER,
    load INTEGER,
    blockers INTEGER,
    need_help INTEGER,
    PRIMARY KEY (user_id, team_id, day)
);
"""

# Order matters: it is also the order questions are asked in.
ANSWER_FIELDS = ("mood", "load", "blockers", "need_help")

_conn: Optional[aiosqlite.Connection] = None


def _db() -> aiosqlite.Connection:
    assert _conn is not None, "init_db() was not called"
    return _conn


async def init_db(path: str) -> aiosqlite.Connection:
    global _conn
    _conn = await aiosqlite.connect(path)
    _conn.row_factory = aiosqlite.Row
    await _conn.execute("PRAGMA journal_mode=WAL")
    await _conn.executescript(SCHEMA)
    await _conn.commit()
    return _conn


async def close_db() -> None:
    if _conn is not None:
        await _conn.close()


# --- teams -----------------------------------------------------------------

async def generate_unique_code() -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        code = "".join(secrets.choice(alphabet) for _ in range(8))
        if await get_team_by_code(code) is None:
            return code


async def create_team(name: str, code: str, admin_id: int, survey_time: str) -> int:
    cur = await _db().execute(
        "INSERT INTO teams (name, code, admin_id, survey_time, created_at) VALUES (?, ?, ?, ?, ?)",
        (name, code, admin_id, survey_time, datetime.utcnow().isoformat()),
    )
    await _db().commit()
    return cur.lastrowid


async def get_team(team_id: int) -> Optional[aiosqlite.Row]:
    cur = await _db().execute("SELECT * FROM teams WHERE id = ?", (team_id,))
    return await cur.fetchone()


async def get_team_by_code(code: str) -> Optional[aiosqlite.Row]:
    cur = await _db().execute("SELECT * FROM teams WHERE code = ?", (code,))
    return await cur.fetchone()


async def get_all_teams() -> list[aiosqlite.Row]:
    cur = await _db().execute("SELECT * FROM teams")
    return await cur.fetchall()


async def get_teams_by_survey_time(hhmm: str) -> list[aiosqlite.Row]:
    cur = await _db().execute("SELECT * FROM teams WHERE survey_time = ?", (hhmm,))
    return await cur.fetchall()


async def update_survey_time(team_id: int, hhmm: str) -> None:
    await _db().execute("UPDATE teams SET survey_time = ? WHERE id = ?", (hhmm, team_id))
    await _db().commit()


# --- memberships -------------------------------------------------------------

async def get_memberships(tg_id: int) -> list[aiosqlite.Row]:
    cur = await _db().execute("SELECT * FROM memberships WHERE tg_id = ?", (tg_id,))
    return await cur.fetchall()


async def get_membership(tg_id: int, team_id: int) -> Optional[aiosqlite.Row]:
    cur = await _db().execute(
        "SELECT * FROM memberships WHERE tg_id = ? AND team_id = ?", (tg_id, team_id)
    )
    return await cur.fetchone()


async def create_membership(tg_id: int, team_id: int, name: str, role: str) -> None:
    await _db().execute(
        "INSERT INTO memberships (tg_id, team_id, name, role, created_at) VALUES (?, ?, ?, ?, ?)",
        (tg_id, team_id, name, role, datetime.utcnow().isoformat()),
    )
    await _db().commit()


async def get_team_members(team_id: int) -> list[aiosqlite.Row]:
    cur = await _db().execute("SELECT * FROM memberships WHERE team_id = ?", (team_id,))
    return await cur.fetchall()


async def update_membership_name(tg_id: int, team_id: int, name: str) -> None:
    await _db().execute(
        "UPDATE memberships SET name = ? WHERE tg_id = ? AND team_id = ?",
        (name, tg_id, team_id),
    )
    await _db().commit()


# --- active team -------------------------------------------------------------

async def get_active_team_id(tg_id: int) -> Optional[int]:
    cur = await _db().execute("SELECT team_id FROM active_team WHERE tg_id = ?", (tg_id,))
    row = await cur.fetchone()
    return row["team_id"] if row else None


async def set_active_team(tg_id: int, team_id: int) -> None:
    await _db().execute(
        """
        INSERT INTO active_team (tg_id, team_id) VALUES (?, ?)
        ON CONFLICT(tg_id) DO UPDATE SET team_id = excluded.team_id
        """,
        (tg_id, team_id),
    )
    await _db().commit()


# --- responses -----------------------------------------------------------------

async def ensure_response_row(user_id: int, team_id: int, day: str) -> None:
    await _db().execute(
        "INSERT OR IGNORE INTO responses (user_id, team_id, day) VALUES (?, ?, ?)",
        (user_id, team_id, day),
    )
    await _db().commit()


async def get_response(user_id: int, team_id: int, day: str) -> Optional[aiosqlite.Row]:
    cur = await _db().execute(
        "SELECT * FROM responses WHERE user_id = ? AND team_id = ? AND day = ?",
        (user_id, team_id, day),
    )
    return await cur.fetchone()


async def set_response_field(user_id: int, team_id: int, day: str, field: str, value: int) -> None:
    if field not in ANSWER_FIELDS:
        raise ValueError(f"unknown response field: {field}")
    await _db().execute(
        f"UPDATE responses SET {field} = ? WHERE user_id = ? AND team_id = ? AND day = ?",
        (value, user_id, team_id, day),
    )
    await _db().commit()


def first_unanswered_field(row: aiosqlite.Row) -> Optional[str]:
    for field in ANSWER_FIELDS:
        if row[field] is None:
            return field
    return None


def is_complete(row: aiosqlite.Row) -> bool:
    return all(row[field] is not None for field in ANSWER_FIELDS)


async def get_responses_for_day(team_id: int, day: str) -> list[aiosqlite.Row]:
    cur = await _db().execute(
        """
        SELECT r.*, m.name AS name
        FROM responses r
        JOIN memberships m ON m.tg_id = r.user_id AND m.team_id = r.team_id
        WHERE r.team_id = ? AND r.day = ?
        """,
        (team_id, day),
    )
    return await cur.fetchall()


async def get_responses_for_range(team_id: int, start_day: str, end_day: str) -> list[aiosqlite.Row]:
    cur = await _db().execute(
        """
        SELECT r.*, m.name AS name
        FROM responses r
        JOIN memberships m ON m.tg_id = r.user_id AND m.team_id = r.team_id
        WHERE r.team_id = ? AND r.day BETWEEN ? AND ?
        ORDER BY r.day
        """,
        (team_id, start_day, end_day),
    )
    return await cur.fetchall()


async def get_responses_for_month(team_id: int, month_prefix: str) -> list[aiosqlite.Row]:
    cur = await _db().execute(
        """
        SELECT r.*, m.name AS name
        FROM responses r
        JOIN memberships m ON m.tg_id = r.user_id AND m.team_id = r.team_id
        WHERE r.team_id = ? AND r.day LIKE ?
        ORDER BY r.day
        """,
        (team_id, f"{month_prefix}%"),
    )
    return await cur.fetchall()
