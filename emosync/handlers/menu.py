import re

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from emosync import config, db, keyboards, reports, states, texts

router = Router()

TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


async def _answer_long(message: Message, text: str, reply_markup=None) -> None:
    from emosync.scheduler import _chunks
    parts = _chunks(text)
    for index, part in enumerate(parts):
        await message.answer(part, reply_markup=reply_markup if index == len(parts) - 1 else None)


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
    kb = keyboards.detail_kb("today", team["id"])
    alert = await reports.build_today_alert(team)
    await _answer_long(message, await reports.build_today_report(team), reply_markup=None if alert else kb)
    if alert:
        await _answer_long(message, alert, reply_markup=kb)


@router.message(F.text == keyboards.BTN_WEEK)
async def week_report(message: Message) -> None:
    team = await _get_admin_active_team(message)
    if team is None:
        return
    await _answer_long(message, await reports.build_week_report_admin(team))


@router.message(F.text == keyboards.BTN_INVITE)
async def invite_link(message: Message) -> None:
    team = await _get_admin_active_team(message)
    if team is None:
        return
    code = await db.rotate_invite(team["id"])
    link = f"https://t.me/{config.BOT_USERNAME}?start={code}"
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
    removable = [m for m in ordered if m["role"] != "admin"]
    await _answer_long(message, "\n".join(lines), reply_markup=keyboards.members_manage_kb(team["id"], removable))


@router.callback_query(F.data.startswith("remove:"))
async def remove_member(callback: CallbackQuery) -> None:
    try:
        _, team_raw, user_raw = callback.data.split(":")
        team_id, user_id = int(team_raw), int(user_raw)
    except (ValueError, AttributeError):
        await callback.answer("Некорректная кнопка.", show_alert=True)
        return
    actor = await db.get_membership(callback.from_user.id, team_id)
    target = await db.get_membership(user_id, team_id)
    if actor is None or actor["role"] != "admin" or target is None or target["role"] == "admin":
        await callback.answer("Не удалось удалить участника.", show_alert=True)
        return
    team = await db.get_team(team_id)
    await callback.message.answer(
        f"Удалить {target['name']} из команды «{team['name']}»?",
        reply_markup=keyboards.confirm_remove_kb(team_id, user_id),
    )
    await callback.answer()


@router.callback_query(F.data == "remove_cancel")
async def remove_cancel(callback: CallbackQuery) -> None:
    await callback.message.edit_text("Удаление отменено.")
    await callback.answer()


@router.callback_query(F.data.startswith("remove_confirm:"))
async def remove_confirm(callback: CallbackQuery) -> None:
    try:
        _, team_raw, user_raw = callback.data.split(":")
        team_id, user_id = int(team_raw), int(user_raw)
    except (ValueError, AttributeError):
        await callback.answer("Некорректная кнопка.", show_alert=True)
        return
    actor = await db.get_membership(callback.from_user.id, team_id)
    target = await db.get_membership(user_id, team_id)
    if actor is None or actor["role"] != "admin" or target is None or target["role"] == "admin":
        await callback.answer("Не удалось удалить участника.", show_alert=True)
        return
    team = await db.get_team(team_id)
    if not await db.delete_membership(user_id, team_id):
        await callback.answer("Не удалось удалить участника.", show_alert=True)
        return
    await callback.message.edit_text(f"{target['name']} удалён(а) из команды «{team['name']}».")
    await callback.answer("Участник удалён.")


@router.callback_query(F.data.startswith("detail:"))
async def show_detail(callback: CallbackQuery) -> None:
    try:
        _, kind, team_id_str = callback.data.split(":")
        team_id = int(team_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некорректная кнопка.", show_alert=True)
        return
    if kind not in {"today", "month"}:
        await callback.answer("Неизвестный отчёт.", show_alert=True)
        return
    membership = await db.get_membership(callback.from_user.id, team_id)
    if membership is None or membership["role"] != "admin":
        await callback.answer()
        return

    team = await db.get_team(team_id)
    if kind == "today":
        text = await reports.build_today_detail(team)
    else:
        text = await reports.build_month_detail(team)
    await _answer_long(callback.message, text)
    await callback.answer()


@router.message(F.text == keyboards.BTN_TIME)
async def ask_survey_time(message: Message, state: FSMContext) -> None:
    team = await _get_admin_active_team(message)
    if team is None:
        return
    await state.set_state(states.AdminSettings.survey_time)
    await state.update_data(team_id=team["id"])
    await message.answer(texts.ask_survey_time_text(team["name"]), reply_markup=keyboards.cancel_kb())


@router.message(states.AdminSettings.survey_time)
async def set_survey_time(message: Message, state: FSMContext) -> None:
    if message.text == keyboards.BTN_CANCEL:
        await state.clear()
        active = await _get_admin_active_team(message)
        await message.answer("Изменение отменено.", reply_markup=keyboards.build_menu_kb("admin" if active else "member"))
        return
    data = await state.get_data()
    team_id = data.get("team_id")
    team = await db.get_team(team_id) if team_id else None
    membership = await db.get_membership(message.from_user.id, team_id) if team_id else None
    if team is None or membership is None or membership["role"] != "admin":
        await state.clear()
        return

    hhmm = (message.text or "").strip()
    match = TIME_RE.match(hhmm)
    if not match:
        await message.answer(texts.INVALID_TIME_FORMAT)
        return
    hhmm = f"{int(match.group(1)):02d}:{match.group(2)}"

    await db.update_survey_time(team["id"], hhmm)
    await state.clear()

    await message.answer(
        texts.survey_time_updated(team["name"], hhmm), reply_markup=keyboards.build_menu_kb("admin")
    )
