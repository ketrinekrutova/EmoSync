"""Builds the text reports shown to admins and members.

Aggregate reports never include names. Names and individual answers only
appear for responses that meet the red-signal rules.

The lead never takes the survey themselves (see scheduler.send_survey_to_user),
so they are excluded from roster/answered counts everywhere here.
"""

import aiosqlite
from datetime import timedelta

from emosync import db, risk, texts, utils


def _answers_word(n: int) -> str:
    return utils.ru_plural(n, "ответ", "ответа", "ответов")


MOOD_EMOJI = {0: "🙂", 1: "😐", 2: "🙁"}
LOAD_COLOR = {0: "🟩", 1: "🟨", 2: "🟥"}


def _fmt_mood(v: int) -> str:
    return MOOD_EMOJI[v]


def _fmt_load(v: int) -> str:
    return LOAD_COLOR[v]


def format_response_details(row: aiosqlite.Row) -> str:
    return (
        f"настроение: {texts.MOOD_LABELS[row['mood']]}\n"
        f"нагрузка: {texts.LOAD_LABELS[row['load']]}\n"
        f"трудности: {texts.YES_NO[row['blockers']]}\n"
        f"нужна помощь: {texts.YES_NO[row['need_help']]}"
    )


def _complete(rows: list[aiosqlite.Row]) -> list[aiosqlite.Row]:
    return [r for r in rows if db.is_complete(r)]


def _non_admin(members: list[aiosqlite.Row]) -> list[aiosqlite.Row]:
    return [m for m in members if m["role"] != "admin"]


async def _signal_counts(rows: list[aiosqlite.Row]) -> dict[str, int]:
    counts = {"green": 0, "yellow": 0, "red": 0}
    for r in rows:
        evaluated = await risk.evaluate(r["user_id"], r["team_id"], r["day"], row=r)
        tier = await risk.display_tier(r["user_id"], r["team_id"], r["day"], row=r, evaluated=evaluated)
        counts[tier] += 1
    return counts


def _atmosphere_block(signals: dict[str, int]) -> list[str]:
    return [
        "Атмосфера:",
        f"🟢 спокойно - {signals['green']}",
        f"🟡 требует внимания - {signals['yellow']}",
        f"🔴 тревожно - {signals['red']}",
    ]


async def _red_rows(rows: list[aiosqlite.Row]) -> list[aiosqlite.Row]:
    result = []
    for r in rows:
        sig, _reason = await risk.evaluate(r["user_id"], r["team_id"], r["day"], row=r)
        if sig == "red":
            result.append(r)
    return result


async def build_today_report(team: aiosqlite.Row) -> str:
    day = utils.today_str()
    members = _non_admin(await db.get_team_members(team["id"]))
    responses = await db.get_responses_for_day(team["id"], day)
    completed = _complete(responses)
    mood_counts = {0: 0, 1: 0, 2: 0}
    load_counts = {0: 0, 1: 0, 2: 0}
    blockers_count = 0
    need_help_count = 0
    for r in completed:
        mood_counts[r["mood"]] += 1
        load_counts[r["load"]] += 1
        blockers_count += r["blockers"]
        need_help_count += r["need_help"]

    signals = await _signal_counts(completed)

    lines = [
        f"📊 Сегодня в команде «{team['name']}»",
        "",
        f"Ответили: {len(completed)} из {len(members)}",
        "",
        "Настроение:",
        f"🙂 хорошее - {mood_counts[0]}",
        f"😐 нормальное - {mood_counts[1]}",
        f"🙁 плохое - {mood_counts[2]}",
        "",
        "Нагрузка:",
        f"🟩 низкая - {load_counts[0]}",
        f"🟨 средняя - {load_counts[1]}",
        f"🟥 высокая - {load_counts[2]}",
        "",
        f"С трудностями: {blockers_count}",
        f"Просят помощь: {need_help_count}",
        "",
        *_atmosphere_block(signals),
    ]

    return "\n".join(lines)


async def build_today_alert(team: aiosqlite.Row) -> str | None:
    day = utils.today_str()
    responses = await db.get_responses_for_day(team["id"], day)
    completed = _complete(responses)
    red_rows = await _red_rows(completed)
    if not red_rows:
        return None

    blocks = ["🔴 Стоит поговорить в первую очередь:"]
    for r in red_rows:
        blocks.append(f"{r['name']}\n{format_response_details(r)}")

    return "\n\n".join(blocks)


async def _detail_mark(row: aiosqlite.Row) -> str:
    evaluated = await risk.evaluate(row["user_id"], row["team_id"], row["day"], row=row)
    _sig, reason = evaluated
    if reason == "repeated_bad_mark":
        return "📉"
    tier = await risk.display_tier(row["user_id"], row["team_id"], row["day"], row=row, evaluated=evaluated)
    return risk.SIGNAL_EMOJI[tier]


async def build_today_detail(team: aiosqlite.Row) -> str:
    day = utils.today_str()
    responses = await db.get_responses_for_day(team["id"], day)
    completed = _complete(responses)
    red_rows = await _red_rows(completed)
    if not red_rows:
        return f"В «{team['name']}» сегодня нет красных сигналов. Индивидуальные ответы скрыты."

    blocks = [f"🔍 Подробно за сегодня - «{team['name']}»"]
    for r in sorted(red_rows, key=lambda x: x["name"]):
        mark = await _detail_mark(r)
        avg = risk.average(r)
        blocks.append(
            f"{mark} {r['name']}\n"
            f"настроение: {_fmt_mood(r['mood'])}\n"
            f"нагрузка: {_fmt_load(r['load'])}\n"
            f"трудности: {texts.YES_NO[r['blockers']]}\n"
            f"помощь: {texts.YES_NO[r['need_help']]}\n"
            f"средний балл: {avg:.1f}"
        )
    blocks.append(risk.SCORE_SCALE_EXPLAINER)
    return "\n\n".join(blocks)


def week_period(completed_period: bool) -> tuple[str, str]:
    today = utils.now().date()
    start_day = today - timedelta(days=today.weekday())
    if completed_period:
        start_day -= timedelta(days=7)
        end_day = start_day + timedelta(days=6)
    else:
        end_day = today
    return start_day.isoformat(), end_day.isoformat()


async def build_week_report_admin(team: aiosqlite.Row, completed_period: bool = False) -> str:
    start, end = week_period(completed_period)
    responses = await db.get_responses_for_range(team["id"], start, end)
    completed = _complete(responses)
    signals = await _signal_counts(completed)

    lines = [
        f"📈 Итоги недели ({utils.ru_date(start)} - {utils.ru_date(end)}) для команды «{team['name']}»",
        "",
        f"Ответов: {len(completed)}",
        "",
        *_atmosphere_block(signals),
        "",
    ]

    red_rows = await _red_rows(completed)
    if red_rows:
        lines.append("🔴 Красные сигналы по дням:")
        for r in red_rows:
            details = format_response_details(r).replace("\n", ", ")
            lines.append(f"{utils.ru_date(r['day'])} - {r['name']}: {details}")
    else:
        lines.append("На этой неделе красных сигналов не было 🎉")

    return "\n".join(lines)


async def build_week_report_member(team: aiosqlite.Row, completed_period: bool = False) -> str:
    start, end = week_period(completed_period)
    responses = await db.get_responses_for_range(team["id"], start, end)
    completed = _complete(responses)

    if not completed:
        return (
            f"На этой неделе в команде «{team['name']}» было немного ответов на опросы. "
            "Спасибо всем, кто прошёл 🙌 Хороших выходных!"
        )

    good_mood = sum(1 for r in completed if r["mood"] == 0)
    good_share = round(100 * good_mood / len(completed))

    lines = [
        f"🙌 Итоги недели для команды «{team['name']}»",
        "",
        f"На этой неделе собрано {len(completed)} {_answers_word(len(completed))} на опросы.",
        f"У {good_share}% из них было хорошее настроение.",
        "",
        "Спасибо, что делитесь - это помогает команде поддерживать друг друга. "
        "Хороших выходных! 💛",
    ]
    return "\n".join(lines)


async def build_month_report_admin(team: aiosqlite.Row) -> str:
    prefix = (utils.now().date().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    responses = await db.get_responses_for_month(team["id"], prefix)
    completed = _complete(responses)
    signals = await _signal_counts(completed)

    lines = [
        f"🗓 Итоги месяца ({utils.ru_month(prefix)}) для команды «{team['name']}»",
        "",
        f"Ответов: {len(completed)}",
        "",
        *_atmosphere_block(signals),
        "",
    ]

    red_rows = await _red_rows(completed)
    if red_rows:
        lines.append("🔴 Красные сигналы за месяц:")
        for r in red_rows:
            details = format_response_details(r).replace("\n", ", ")
            lines.append(f"{utils.ru_date(r['day'])} - {r['name']}: {details}")
    else:
        lines.append("В этом месяце красных сигналов не было 🎉")

    return "\n".join(lines)


async def build_month_detail(team: aiosqlite.Row) -> str:
    prefix = (utils.now().date().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    responses = await db.get_responses_for_month(team["id"], prefix)
    completed = _complete(responses)
    if not completed:
        return f"В «{team['name']}» пока нет завершённых опросов за этот месяц."

    red_rows = await _red_rows(completed)
    if not red_rows:
        return f"В «{team['name']}» за {utils.ru_month(prefix)} нет красных сигналов. Индивидуальные ответы скрыты."

    # Only people with at least one red day get shown in detail, but their
    # average/day-count must cover the whole month, not just the red days.
    flagged_ids = {r["user_id"] for r in red_rows}
    red_days_by_user: dict[int, int] = {}
    for r in red_rows:
        red_days_by_user[r["user_id"]] = red_days_by_user.get(r["user_id"], 0) + 1

    per_person: dict[int, list[aiosqlite.Row]] = {}
    names: dict[int, str] = {}
    for r in completed:
        if r["user_id"] not in flagged_ids:
            continue
        per_person.setdefault(r["user_id"], []).append(r)
        names[r["user_id"]] = r["name"]

    lines = [f"🔍 Подробно за месяц ({utils.ru_month(prefix)}) - «{team['name']}»", ""]
    for user_id, rows in sorted(per_person.items(), key=lambda kv: names[kv[0]]):
        person_avg = sum(risk.average(r) for r in rows) / len(rows)
        red_days = red_days_by_user[user_id]
        lines.append(
            f"{names[user_id]}: средний балл {person_avg:.1f}  🔴 {red_days} ред-дн.  (дней: {len(rows)})"
        )
    lines += ["", risk.SCORE_SCALE_EXPLAINER]
    return "\n".join(lines)
