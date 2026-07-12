"""Risk scoring for daily survey responses.

Each answer is converted onto a common 1-5 "how much this needs attention"
scale and averaged into one daily score:

    mood       :)=1   :|=3   :(=5
    load       низкая=1  средняя=3  высокая=5
    blockers   нет=2   есть=5
    need_help  нет=2   да=5

A day is flagged red (the *actionable* signal - drives instant alerts and
the "who to talk to" lists) immediately if either:
  - the daily average is above RED_AVERAGE_THRESHOLD, or
  - the person explicitly asked for help (never silently averaged away
    by otherwise-fine answers)

It is also flagged red if the average has sat in the "plateau" band
(~3, i.e. chronically so-so) for PLATEAU_DAYS days running -- a flat,
persistently mediocre signal a single day's score would miss but that
often precedes burnout.

Separately, `display_tier` buckets a response into green/yellow/red for
the aggregate "Атмосфера" line -- everything red-flagged is red; anything
else with an elevated average (>= YELLOW_AVERAGE_THRESHOLD) is yellow;
the rest is green. This tier is display-only texture, not a new alert.
"""

from emosync import db, utils

MOOD_SCORE = {0: 1, 1: 3, 2: 5}
LOAD_SCORE = {0: 1, 1: 3, 2: 5}
BLOCKERS_SCORE = {0: 2, 1: 5}
NEED_HELP_SCORE = {0: 2, 1: 5}

RED_AVERAGE_THRESHOLD = 4.0
YELLOW_AVERAGE_THRESHOLD = 3.0
PLATEAU_LOW = 2.5
PLATEAU_HIGH = 3.5
PLATEAU_DAYS = 3

SIGNAL_EMOJI = {"green": "🟢", "yellow": "🟡", "red": "🔴"}

SCORE_SCALE_EXPLAINER = (
    "Средний балл - от 1.0 (всё хорошо по всем ответам) до 5.0 (максимальная "
    "тревожность). Выше 4 - красный флаг сразу; 📉 значит три дня подряд "
    "ровное «так себе» (около 3) без явных проблем по отдельности."
)


def average(row) -> float:
    return (
        MOOD_SCORE[row["mood"]]
        + LOAD_SCORE[row["load"]]
        + BLOCKERS_SCORE[row["blockers"]]
        + NEED_HELP_SCORE[row["need_help"]]
    ) / 4


def is_plateau(avg: float) -> bool:
    return PLATEAU_LOW <= avg <= PLATEAU_HIGH


def is_instant_red(row) -> bool:
    return average(row) > RED_AVERAGE_THRESHOLD or row["need_help"] == 1


async def has_plateau_streak(user_id: int, team_id: int, day: str) -> bool:
    for d in utils.last_n_days(day, PLATEAU_DAYS):
        row = await db.get_response(user_id, team_id, d)
        if row is None or not db.is_complete(row):
            return False
        if not is_plateau(average(row)):
            return False
    return True


async def evaluate(user_id: int, team_id: int, day: str, row=None) -> tuple[str, str | None]:
    """Returns (signal, reason). signal is 'red' or 'green'.
    reason is 'instant', 'plateau', or None."""
    if row is None:
        row = await db.get_response(user_id, team_id, day)
    if row is None or not db.is_complete(row):
        return "green", None

    if is_instant_red(row):
        return "red", "instant"
    if await has_plateau_streak(user_id, team_id, day):
        return "red", "plateau"
    return "green", None


async def display_tier(
    user_id: int, team_id: int, day: str, row=None, evaluated: tuple[str, str | None] | None = None
) -> str:
    """Returns 'green' / 'yellow' / 'red' for aggregate display."""
    if row is None:
        row = await db.get_response(user_id, team_id, day)
    sig, _reason = evaluated if evaluated is not None else await evaluate(user_id, team_id, day, row=row)
    if sig == "red":
        return "red"
    if row is not None and db.is_complete(row) and average(row) >= YELLOW_AVERAGE_THRESHOLD:
        return "yellow"
    return "green"
