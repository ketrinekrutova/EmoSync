import secrets
import string
from datetime import datetime, timedelta
from typing import Optional

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    code TEXT NOT NULL UNIQUE,
    admin_id INTEGER NOT NULL,
    survey_time TEXT NOT NULL DEFAULT '17:00',
    invite_created_at TEXT,
    invite_used_at TEXT,
    invite_uses INTEGER NOT NULL DEFAULT 0,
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
    completed_at TEXT,
    alert_claimed_at TEXT,
    alert_sent_at TEXT,
    PRIMARY KEY (user_id, team_id, day)
);

CREATE TABLE IF NOT EXISTS survey_deliveries (
    user_id INTEGER NOT NULL, team_id INTEGER NOT NULL, day TEXT NOT NULL,
    field TEXT,
    claimed_at TEXT NOT NULL,
    delivered_at TEXT,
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
    # Lightweight migrations for databases created by earlier MVP versions.
    columns = {
        row["name"]
        for row in await (await _conn.execute("PRAGMA table_info(responses)")).fetchall()
    }
    if "completed_at" not in columns:
        await _conn.execute("ALTER TABLE responses ADD COLUMN completed_at TEXT")
    if "alert_claimed_at" not in columns:
        await _conn.execute("ALTER TABLE responses ADD COLUMN alert_claimed_at TEXT")
    if "alert_sent_at" not in columns:
        await _conn.execute("ALTER TABLE responses ADD COLUMN alert_sent_at TEXT")
    team_columns = {
        row["name"] for row in await (await _conn.execute("PRAGMA table_info(teams)")).fetchall()
    }
    if "invite_created_at" not in team_columns:
        await _conn.execute("ALTER TABLE teams ADD COLUMN invite_created_at TEXT")
    if "invite_used_at" not in team_columns:
        await _conn.execute("ALTER TABLE teams ADD COLUMN invite_used_at TEXT")
    if "invite_uses" not in team_columns:
        await _conn.execute("ALTER TABLE teams ADD COLUMN invite_uses INTEGER NOT NULL DEFAULT 0")
    delivery_columns = {
        row["name"]
        for row in await (await _conn.execute("PRAGMA table_info(survey_deliveries)")).fetchall()
    }
    if "field" not in delivery_columns:
        await _conn.execute("ALTER TABLE survey_deliveries ADD COLUMN field TEXT")
    if "delivered_at" not in delivery_columns:
        await _conn.execute("ALTER TABLE survey_deliveries ADD COLUMN delivered_at TEXT")
    await _conn.commit()
    return _conn


async def close_db() -> None:
    global _conn
    if _conn is not None:
        await _conn.close()
        _conn = None


# --- teams -----------------------------------------------------------------

async def generate_unique_code() -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        code = "".join(secrets.choice(alphabet) for _ in range(8))
        if await get_team_by_code(code) is None:
            return code


async def create_team(name: str, code: str, admin_id: int, survey_time: str) -> int:
    cur = await _db().execute(
        """INSERT INTO teams
           (name, code, admin_id, survey_time, invite_created_at, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (name, code, admin_id, survey_time, datetime.utcnow().isoformat(), datetime.utcnow().isoformat()),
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


async def delete_membership(tg_id: int, team_id: int) -> bool:
    """Remove a member and repair their active-team pointer; admins are protected."""
    await _db().execute("BEGIN IMMEDIATE")
    try:
        cur = await _db().execute(
            "DELETE FROM memberships WHERE tg_id = ? AND team_id = ? AND role = 'member'",
            (tg_id, team_id),
        )
        if cur.rowcount != 1:
            await _db().rollback()
            return False
        active = await (await _db().execute(
            "SELECT team_id FROM active_team WHERE tg_id = ?", (tg_id,)
        )).fetchone()
        if active is not None and active["team_id"] == team_id:
            replacement = await (await _db().execute(
                "SELECT team_id FROM memberships WHERE tg_id = ? ORDER BY created_at LIMIT 1",
                (tg_id,),
            )).fetchone()
            if replacement:
                await _db().execute(
                    "UPDATE active_team SET team_id = ? WHERE tg_id = ?",
                    (replacement["team_id"], tg_id),
                )
            else:
                await _db().execute("DELETE FROM active_team WHERE tg_id = ?", (tg_id,))
        await _db().commit()
        return True
    except Exception:
        await _db().rollback()
        raise


async def claim_survey_delivery(
    user_id: int, team_id: int, day: str, field: str, lease_seconds: int = 120
) -> bool:
    """Claim a prompt delivery lease.

    A different next field is immediately claimable; an identical field is
    claimable again after the lease, recovering from process crashes.
    """
    now = datetime.utcnow()
    cutoff = (now - timedelta(seconds=lease_seconds)).isoformat()
    cur = await _db().execute(
        """INSERT INTO survey_deliveries
             (user_id, team_id, day, field, claimed_at, delivered_at)
           VALUES (?, ?, ?, ?, ?, NULL)
           ON CONFLICT(user_id, team_id, day) DO UPDATE SET
             field = excluded.field, claimed_at = excluded.claimed_at,
             delivered_at = NULL
           WHERE survey_deliveries.field IS NOT excluded.field
              OR (survey_deliveries.delivered_at IS NULL
                  AND survey_deliveries.claimed_at <= ?)""",
        (user_id, team_id, day, field, now.isoformat(), cutoff),
    )
    await _db().commit()
    return cur.rowcount == 1


async def mark_survey_delivery_sent(user_id: int, team_id: int, day: str, field: str) -> None:
    await _db().execute(
        """UPDATE survey_deliveries SET delivered_at = ?
           WHERE user_id = ? AND team_id = ? AND day = ? AND field = ?""",
        (datetime.utcnow().isoformat(), user_id, team_id, day, field),
    )
    await _db().commit()


async def release_survey_delivery(user_id: int, team_id: int, day: str) -> None:
    await _db().execute(
        "DELETE FROM survey_deliveries WHERE user_id = ? AND team_id = ? AND day = ?",
        (user_id, team_id, day),
    )
    await _db().commit()


INVITE_TTL_SECONDS = 48 * 3600
MAX_INVITE_USES = 15


async def rotate_invite(team_id: int) -> str:
    code = await generate_unique_code()
    await _db().execute(
        "UPDATE teams SET code = ?, invite_created_at = ?, invite_used_at = NULL, invite_uses = 0 WHERE id = ?",
        (code, datetime.utcnow().isoformat(), team_id),
    )
    await _db().commit()
    return code


async def consume_invite(
    code: str, tg_id: int, name: str, now: Optional[datetime] = None, ttl_seconds: int = INVITE_TTL_SECONDS
) -> Optional[aiosqlite.Row]:
    current = now or datetime.utcnow()
    cutoff = (current - timedelta(seconds=ttl_seconds)).isoformat()
    await _db().execute("BEGIN IMMEDIATE")
    try:
        cur = await _db().execute(
            """UPDATE teams SET invite_uses = invite_uses + 1, invite_used_at = ?
               WHERE code = ? AND invite_uses < ?
                 AND invite_created_at IS NOT NULL AND invite_created_at >= ?""",
            (current.isoformat(), code, MAX_INVITE_USES, cutoff),
        )
        if cur.rowcount != 1:
            await _db().rollback()
            return None
        team = await (await _db().execute("SELECT * FROM teams WHERE code = ?", (code,))).fetchone()
        await _db().execute(
            """INSERT INTO memberships (tg_id, team_id, name, role, created_at)
               VALUES (?, ?, ?, 'member', ?)""",
            (tg_id, team["id"], name, current.isoformat()),
        )
        await _db().commit()
        return team
    except Exception:
        await _db().rollback()
        raise


async def submit_expected_answer(
    user_id: int, team_id: int, day: str, field: str, value: int
) -> tuple[bool, Optional[aiosqlite.Row]]:
    """Atomically accept exactly the next answer of an existing survey.

    Returns ``(accepted, row)``. The conditional update makes duplicate,
    stale and out-of-order callback clicks harmless even when processed by
    concurrent handler tasks. The scheduler must have created the row first.
    """
    if field not in ANSWER_FIELDS:
        return False, await get_response(user_id, team_id, day)

    index = ANSWER_FIELDS.index(field)
    predicates = [f"{field} IS NULL", "completed_at IS NULL"]
    predicates.extend(f"{name} IS NOT NULL" for name in ANSWER_FIELDS[:index])
    predicates.extend(f"{name} IS NULL" for name in ANSWER_FIELDS[index + 1 :])
    completing = field == ANSWER_FIELDS[-1]
    completed_sql = ", completed_at = ?" if completing else ""
    params: list[object] = [value]
    if completing:
        params.append(datetime.utcnow().isoformat())
    params.extend((user_id, team_id, day))

    cur = await _db().execute(
        f"""
        UPDATE responses SET {field} = ?{completed_sql}
        WHERE user_id = ? AND team_id = ? AND day = ?
          AND {' AND '.join(predicates)}
        """,
        params,
    )
    await _db().commit()
    return cur.rowcount == 1, await get_response(user_id, team_id, day)


async def claim_red_alert(user_id: int, team_id: int, day: str) -> bool:
    """Acquire/reclaim a two-minute lease for an unsent red alert."""
    now = datetime.utcnow()
    cutoff = (now - timedelta(seconds=120)).isoformat()
    cur = await _db().execute(
        """
        UPDATE responses SET alert_claimed_at = ?
        WHERE user_id = ? AND team_id = ? AND day = ?
          AND completed_at IS NOT NULL
          AND alert_sent_at IS NULL
          AND (alert_claimed_at IS NULL OR alert_claimed_at <= ?)
        """,
        (now.isoformat(), user_id, team_id, day, cutoff),
    )
    await _db().commit()
    return cur.rowcount == 1


async def release_red_alert(user_id: int, team_id: int, day: str) -> None:
    """Release a failed delivery claim so a retry can claim it."""
    await _db().execute(
        "UPDATE responses SET alert_claimed_at = NULL WHERE user_id = ? AND team_id = ? AND day = ?",
        (user_id, team_id, day),
    )
    await _db().commit()


async def mark_red_alert_sent(user_id: int, team_id: int, day: str) -> None:
    """Mark final evaluation/delivery durably and clear its lease."""
    await _db().execute(
        """UPDATE responses SET alert_sent_at = ?, alert_claimed_at = NULL
           WHERE user_id = ? AND team_id = ? AND day = ?""",
        (datetime.utcnow().isoformat(), user_id, team_id, day),
    )
    await _db().commit()


async def get_completed_alert_candidates() -> list[aiosqlite.Row]:
    """Completed responses whose red-alert status has not been sent."""
    cur = await _db().execute(
        """SELECT r.*, m.name, t.name AS team_name, t.admin_id
           FROM responses r
           JOIN memberships m ON m.tg_id = r.user_id AND m.team_id = r.team_id
           JOIN teams t ON t.id = r.team_id
           WHERE r.completed_at IS NOT NULL
             AND r.alert_sent_at IS NULL
           ORDER BY r.day"""
    )
    return await cur.fetchall()


async def get_last_completed_responses(
    user_id: int, team_id: int, through_day: str, limit: int = 3
) -> list[aiosqlite.Row]:
    """Return the last completed survey responses, oldest first."""
    cur = await _db().execute(
        """
        SELECT * FROM (
            SELECT * FROM responses
            WHERE user_id = ? AND team_id = ? AND day <= ?
              AND mood IS NOT NULL AND load IS NOT NULL
              AND blockers IS NOT NULL AND need_help IS NOT NULL
            ORDER BY day DESC LIMIT ?
        ) ORDER BY day ASC
        """,
        (user_id, team_id, through_day, limit),
    )
    return await cur.fetchall()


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
