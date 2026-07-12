import re

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from emosync import config, db, keyboards, reports, states, texts

router = Router()

TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


async def _get_admin_active_team(message: Message):
    active_id = await db.get_active_team_id(message.from_user.id)
    if active_id is None:
        return None
    membership = await db.get_membership(message.from_user.id, active_id)
    if membership is None or membership["role"] != "admin":
        return None
    return await db.get_team(active_id)


@router.message(F.text == keyboards.BTN_TODAY)
async def today_report(message: Message) -> None:
    team = await _get_admin_active_team(message)
    if team is None:
        return
    await message.answer(
        await reports.build_today_report(team),
        reply_markup=keyboards.detail_kb("today", team["id"]),
    )


@router.message(F.text == keyboards.BTN_WEEK)
async def week_report(message: Message) -> None:
    team = await _get_admin_active_team(message)
    if team is None:
        return
    await message.answer(await reports.build_week_report_admin(team))


@router.message(F.text == keyboards.BTN_INVITE)
async def invite_link(message: Message) -> None:
    team = await _get_admin_active_team(message)
    if team is None:
        return
    link = f"https://t.me/{config.BOT_USERNAME}?start={team['code']}"
    await message.answer(texts.invite_link_text(team["name"], link))


@router.message(F.text == keyboards.BTN_MEMBERS)
async def show_members(message: Message) -> None:
    team = await _get_admin_active_team(message)
    if team is None:
        return
    members = await db.get_team_members(team["id"])
    ordered = sorted(members, key=lambda m: (m["role"] != "admin", m["name"]))
    lines = [f"👥 Участники «{team['name']}»", ""]
    for m in ordered:
        lines.append(f"- {m['name']} ({keyboards.ROLE_LABELS[m['role']]})")
    await message.answer("\n".join(lines))


@router.callback_query(F.data.startswith("detail:"))
async def show_detail(callback: CallbackQuery) -> None:
    _, kind, team_id_str = callback.data.split(":")
    team_id = int(team_id_str)
    membership = await db.get_membership(callback.from_user.id, team_id)
    if membership is None or membership["role"] != "admin":
        await callback.answer()
        return

    team = await db.get_team(team_id)
    if kind == "today":
        text = await reports.build_today_detail(team)
    else:
        text = await reports.build_month_detail(team)
    await callback.message.answer(text)
    await callback.answer()


@router.message(F.text == keyboards.BTN_TIME)
async def ask_survey_time(message: Message, state: FSMContext) -> None:
    team = await _get_admin_active_team(message)
    if team is None:
        return
    await state.set_state(states.AdminSettings.survey_time)
    await message.answer(texts.ask_survey_time_text(team["name"]))


@router.message(states.AdminSettings.survey_time)
async def set_survey_time(message: Message, state: FSMContext) -> None:
    team = await _get_admin_active_team(message)
    if team is None:
        await state.clear()
        return

    hhmm = (message.text or "").strip()
    if not TIME_RE.match(hhmm):
        await message.answer(texts.INVALID_TIME_FORMAT)
        return

    await db.update_survey_time(team["id"], hhmm)
    await state.clear()

    await message.answer(
        texts.survey_time_updated(team["name"], hhmm), reply_markup=keyboards.build_menu_kb("admin")
    )
