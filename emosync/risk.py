"""Risk scoring and the MVP's three-survey red-signal rule.

A response is immediately red when at least two answer dimensions have a
high-risk score. Otherwise it contributes to the red tier only on the third
(or later) completed survey when either:

* the same answer dimension has a concern score >= 4 in each of the last
  three completed surveys; or
* the mean of the three daily overall scores is strictly greater than 3/5.

"Completed surveys" is intentional: weekends and missed surveys do not break
the sequence. This models the last three actual scheduled check-ins rather
than three adjacent calendar dates.
"""

from emosync import db

MOOD_SCORE = {0: 1, 1: 3, 2: 5}
LOAD_SCORE = {0: 1, 1: 3, 2: 5}
BLOCKERS_SCORE = {0: 2, 1: 5}
NEED_HELP_SCORE = {0: 2, 1: 5}
FIELD_SCORES = {
    "mood": MOOD_SCORE,
    "load": LOAD_SCORE,
    "blockers": BLOCKERS_SCORE,
    "need_help": NEED_HELP_SCORE,
}

HISTORY_SIZE = 3
BAD_MARK_THRESHOLD = 4
IMMEDIATE_BAD_DIMENSIONS = 2
HISTORY_AVERAGE_THRESHOLD = 3.0
YELLOW_AVERAGE_THRESHOLD = 3.0

SIGNAL_EMOJI = {"green": "🟢", "yellow": "🟡", "red": "🔴"}
SCORE_SCALE_EXPLAINER = (
    "Средний балл — от 1.5 (всё хорошо) до 5.0 (максимальная тревожность). "
    "Красный сигнал появляется сразу при двух плохих показателях, если один плохой "
    "показатель повторился в 3 опросах или средний балл последних 3 опросов выше 3."
)


def average(row) -> float:
    return sum(FIELD_SCORES[field][row[field]] for field in db.ANSWER_FIELDS) / 4


def _repeated_bad_mark(rows) -> bool:
    return any(
        all(FIELD_SCORES[field][row[field]] >= BAD_MARK_THRESHOLD for row in rows)
        for field in db.ANSWER_FIELDS
    )


def _bad_dimension_count(row) -> int:
    return sum(
        FIELD_SCORES[field][row[field]] >= BAD_MARK_THRESHOLD
        for field in db.ANSWER_FIELDS
    )


async def evaluate(user_id: int, team_id: int, day: str, row=None) -> tuple[str, str | None]:
    if row is None:
        row = await db.get_response(user_id, team_id, day)
    if row is None or not db.is_complete(row):
        return "green", None
    if _bad_dimension_count(row) >= IMMEDIATE_BAD_DIMENSIONS:
        return "red", "multiple_bad_marks"

    history = await db.get_last_completed_responses(user_id, team_id, day, HISTORY_SIZE)
    if len(history) < HISTORY_SIZE:
        return "green", None
    if _repeated_bad_mark(history):
        return "red", "repeated_bad_mark"
    if sum(average(item) for item in history) / HISTORY_SIZE > HISTORY_AVERAGE_THRESHOLD:
        return "red", "three_survey_average"
    return "green", None


async def display_tier(
    user_id: int, team_id: int, day: str, row=None,
    evaluated: tuple[str, str | None] | None = None,
) -> str:
    if row is None:
        row = await db.get_response(user_id, team_id, day)
    signal, _ = evaluated if evaluated is not None else await evaluate(
        user_id, team_id, day, row=row
    )
    if signal == "red":
        return "red"
    if row is not None and db.is_complete(row) and average(row) >= YELLOW_AVERAGE_THRESHOLD:
        return "yellow"
    return "green"
