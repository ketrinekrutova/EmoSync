"""Build anonymous team-level reports after sufficient participation."""

import aiosqlite
from datetime import timedelta

from emosync import db, risk, utils


MIN_PARTICIPATION_SHARE = 0.70
WEEKLY_REQUIRED_RESPONSES = 2


def _answers_word(n: int) -> str:
    return utils.ru_plural(n, "ответ", "ответа", "ответов")


def _complete(rows: list[aiosqlite.Row]) -> list[aiosqlite.Row]:
    return [r for r in rows if db.is_complete(r)]


def _non_admin(members: list[aiosqlite.Row]) -> list[aiosqlite.Row]:
    return [m for m in members if m["role"] != "admin"]


def _participation_percent(completed_count: int, expected_count: int) -> int:
    if expected_count == 0:
        return 0
    return round(100 * completed_count / expected_count)


def _has_valid_participation(completed_count: int, expected_count: int) -> bool:
    return expected_count > 0 and completed_count / expected_count >= MIN_PARTICIPATION_SHARE


def _weekly_participation(
    rows: list[aiosqlite.Row], members: list[aiosqlite.Row]
) -> tuple[int, int]:
    completed_by_user = {member["tg_id"]: 0 for member in members}
    for row in rows:
        if row["user_id"] in completed_by_user and db.is_complete(row):
            completed_by_user[row["user_id"]] += 1
    qualified = sum(
        count >= WEEKLY_REQUIRED_RESPONSES for count in completed_by_user.values()
    )
    return qualified, len(members)


def _insufficient_participation(
    team_name: str, title: str, completed_count: int, expected_count: int
) -> str:
    percent = _participation_percent(completed_count, expected_count)
    return (
        f"{title} для команды «{team_name}»\n\n"
        f"Статистика не сформирована: ответили {percent}%. "
        "Для валидной статистики нужно не менее 70% ответов."
    )


def _insufficient_weekly_participation(
    team_name: str, title: str, qualified_count: int, member_count: int
) -> str:
    percent = _participation_percent(qualified_count, member_count)
    return (
        f"{title} для команды «{team_name}»\n\n"
        f"Статистика не сформирована: {percent}% сотрудников ответили минимум "
        "на 2 из 3 опросов. Нужно не менее 70%."
    )


async def _signal_counts(rows: list[aiosqlite.Row]) -> dict[str, int]:
    counts = {"green": 0, "yellow": 0, "red": 0}
    for r in rows:
        evaluated = await risk.evaluate(r["user_id"], r["team_id"], r["day"], row=r)
        tier = await risk.display_tier(
            r["user_id"], r["team_id"], r["day"], row=r, evaluated=evaluated
        )
        counts[tier] += 1
    return counts


def _atmosphere_block(signals: dict[str, int]) -> list[str]:
    return [
        "Атмосфера:",
        f"🟢 спокойно - {signals['green']}",
        f"🟡 требует внимания - {signals['yellow']}",
        f"🔴 тревожно - {signals['red']}",
    ]


async def build_today_report(team: aiosqlite.Row) -> str:
    day = utils.today_str()
    members = _non_admin(await db.get_team_members(team["id"]))
    responses = await db.get_responses_for_day(team["id"], day)
    completed = _complete(responses)
    if not _has_valid_participation(len(completed), len(members)):
        return _insufficient_participation(
            team["name"], "📊 Сегодня", len(completed), len(members)
        )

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

    participation = _participation_percent(len(completed), len(members))
    lines = [
        f"📊 Сегодня в команде «{team['name']}»",
        "",
        f"Ответили: {len(completed)} из {len(members)} ({participation}%)",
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


async def build_today_detail(team: aiosqlite.Row) -> str:
    return await build_today_report(team)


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
    members = _non_admin(await db.get_team_members(team["id"]))
    qualified, member_count = _weekly_participation(responses, members)
    if not _has_valid_participation(qualified, member_count):
        return _insufficient_weekly_participation(
            team["name"],
            f"📈 Итоги недели ({utils.ru_date(start)} - {utils.ru_date(end)})",
            qualified,
            member_count,
        )

    signals = await _signal_counts(completed)
    participation = _participation_percent(qualified, member_count)

    lines = [
        f"📈 Итоги недели ({utils.ru_date(start)} - {utils.ru_date(end)}) для команды «{team['name']}»",
        "",
        f"Участие: {qualified} из {member_count} сотрудников ({participation}%) "
        "ответили минимум на 2 из 3 опросов.",
        f"Всего завершённых опросов: {len(completed)}",
        "",
        *_atmosphere_block(signals),
        "",
        "Все результаты анонимны и агрегированы по команде.",
    ]

    return "\n".join(lines)


async def build_week_report_member(team: aiosqlite.Row, completed_period: bool = False) -> str:
    start, end = week_period(completed_period)
    responses = await db.get_responses_for_range(team["id"], start, end)
    completed = _complete(responses)
    members = _non_admin(await db.get_team_members(team["id"]))
    qualified, member_count = _weekly_participation(responses, members)

    if not _has_valid_participation(qualified, member_count):
        return _insufficient_weekly_participation(
            team["name"],
            "🙌 Итоги недели",
            qualified,
            member_count,
        )

    participation = _participation_percent(qualified, member_count)
    good_mood = sum(1 for r in completed if r["mood"] == 0)
    good_share = round(100 * good_mood / len(completed))

    lines = [
        f"🙌 Итоги недели для команды «{team['name']}»",
        "",
        f"{participation}% сотрудников ответили минимум на 2 из 3 опросов.",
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
    if not _has_valid_participation(len(completed), len(responses)):
        return _insufficient_participation(
            team["name"],
            f"🗓 Итоги месяца ({utils.ru_month(prefix)})",
            len(completed),
            len(responses),
        )

    signals = await _signal_counts(completed)
    participation = _participation_percent(len(completed), len(responses))

    lines = [
        f"🗓 Итоги месяца ({utils.ru_month(prefix)}) для команды «{team['name']}»",
        "",
        f"Ответов: {len(completed)} из {len(responses)} ({participation}%)",
        "",
        *_atmosphere_block(signals),
        "",
        "Все результаты анонимны и агрегированы по команде.",
    ]

    return "\n".join(lines)


async def build_month_detail(team: aiosqlite.Row) -> str:
    return await build_month_report_admin(team)
