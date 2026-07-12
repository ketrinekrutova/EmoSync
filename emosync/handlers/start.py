from aiogram import F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove

from emosync import config, db, keyboards, states, texts

router = Router()


async def _show_active_team(message: Message, tg_id: int) -> None:
    memberships = await db.get_memberships(tg_id)
    if not memberships:
        # Remove the reply keyboard from the team the user may just have left,
        # then offer the inline first-team action on a clean screen.
        await message.answer(texts.START_TEXT, reply_markup=ReplyKeyboardRemove())
        await message.answer("Создай новую команду, когда будешь готов(а):", reply_markup=keyboards.create_team_kb())
        return

    active_id = await db.get_active_team_id(tg_id)
    if active_id is None or not any(m["team_id"] == active_id for m in memberships):
        active_id = memberships[0]["team_id"]
        await db.set_active_team(tg_id, active_id)

    active = next(m for m in memberships if m["team_id"] == active_id)
    team = await db.get_team(active_id)

    await message.answer(
        texts.hub_text(team["name"], active["role"]),
        reply_markup=keyboards.build_menu_kb(active["role"]),
    )


async def _start_team_creation(message: Message, state: FSMContext) -> None:
    await state.set_state(states.Registration.team_name)
    await message.answer(texts.ASK_TEAM_NAME, reply_markup=keyboards.cancel_kb())


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, command: CommandObject) -> None:
    payload = command.args.strip() if command.args else None

    if payload:
        team_any = await db.get_team_by_code(payload)
        existing = (await db.get_membership(message.from_user.id, team_any["id"])) if team_any else None
        if existing is not None:
            await db.set_active_team(message.from_user.id, team_any["id"])
            await message.answer(texts.already_member_of_team(team_any["name"]))
            await _show_active_team(message, message.from_user.id)
            return

        tg_id = message.from_user.id
        display_name = message.from_user.full_name or "Без имени"
        team = await db.consume_invite(payload, tg_id, display_name, ttl_seconds=120)
        if team is None:
            await message.answer(texts.INVALID_INVITE)
            return
        await db.set_active_team(tg_id, team["id"])

        await message.answer(texts.member_welcome(team["name"]))
        await _show_active_team(message, tg_id)
        return

    await _show_active_team(message, message.from_user.id)


@router.callback_query(F.data == "create_team")
async def cb_create_team(callback: CallbackQuery, state: FSMContext) -> None:
    await _start_team_creation(callback.message, state)
    await callback.answer()


@router.message(F.text == keyboards.BTN_CREATE_TEAM)
async def msg_create_team(message: Message, state: FSMContext) -> None:
    await _start_team_creation(message, state)


@router.message(states.Registration.team_name)
async def process_team_name(message: Message, state: FSMContext) -> None:
    if message.text == keyboards.BTN_CANCEL:
        await state.clear()
        await _show_active_team(message, message.from_user.id)
        return
    name = (message.text or "").strip()
    menu_labels = {
        keyboards.BTN_TODAY, keyboards.BTN_WEEK, keyboards.BTN_INVITE,
        keyboards.BTN_TIME, keyboards.BTN_MEMBERS, keyboards.BTN_PROFILE,
        keyboards.BTN_SWITCH, keyboards.BTN_CREATE_TEAM,
    }
    if name in menu_labels:
        await message.answer("Сначала введи название команды или нажми «Отмена».", reply_markup=keyboards.cancel_kb())
        return
    if not name:
        await message.answer(texts.EMPTY_NAME_RETRY)
        return
    if len(name) > 80:
        await message.answer("Название слишком длинное. Используй не больше 80 символов:")
        return

    tg_id = message.from_user.id
    code = await db.generate_unique_code()
    team_id = await db.create_team(name, code, tg_id, config.DEFAULT_SURVEY_TIME)
    await db.create_membership(tg_id, team_id, message.from_user.full_name or "Тимлид", "admin")
    await db.set_active_team(tg_id, team_id)
    await state.clear()

    link = f"https://t.me/{config.BOT_USERNAME}?start={code}"
    await message.answer(texts.admin_team_created(name, link, config.DEFAULT_SURVEY_TIME))
    await message.answer(texts.hub_text(name, "admin"), reply_markup=keyboards.build_menu_kb("admin"))


@router.message(F.text == keyboards.BTN_SWITCH)
async def switch_team_prompt(message: Message) -> None:
    memberships = await db.get_memberships(message.from_user.id)
    if len(memberships) < 2:
        await message.answer(
            "Ты пока состоишь только в одной команде. Создать ещё одну можно кнопкой "
            f"«{keyboards.BTN_CREATE_TEAM}»."
        )
        return
    items = []
    for m in memberships:
        team = await db.get_team(m["team_id"])
        items.append((m["team_id"], team["name"], m["role"]))
    await message.answer("Выбери активную команду:", reply_markup=keyboards.team_switch_kb(items))


@router.callback_query(F.data.startswith("switch:"))
async def cb_switch_team(callback: CallbackQuery) -> None:
    try:
        team_id = int(callback.data.split(":", 1)[1])
    except (ValueError, AttributeError, IndexError):
        await callback.answer("Некорректная кнопка.", show_alert=True)
        return
    membership = await db.get_membership(callback.from_user.id, team_id)
    if membership is None:
        await callback.answer("Команда не найдена.", show_alert=True)
        return

    await db.set_active_team(callback.from_user.id, team_id)
    team = await db.get_team(team_id)
    await callback.message.edit_text(texts.switch_confirmed(team["name"]))
    await callback.answer()

    await callback.message.answer(
        texts.hub_text(team["name"], membership["role"]),
        reply_markup=keyboards.build_menu_kb(membership["role"]),
    )
