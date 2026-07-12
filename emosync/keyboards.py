from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

BTN_TODAY = "📊 Сегодня"
BTN_WEEK = "📈 Неделя"
BTN_INVITE = "🔗 Инвайт-ссылка"
BTN_TIME = "⏰ Время опроса"
BTN_MEMBERS = "👥 Участники"
BTN_PROFILE = "👤 Профиль"
BTN_SWITCH = "🔀 Сменить команду"
BTN_CREATE_TEAM = "➕ Создать команду"
BTN_DETAIL = "🔍 Подробнее"

# Used only for the very first "create your first team" prompt (welcome
# message for brand-new users) -- kept icon-free on purpose.
WELCOME_CREATE_TEAM_TEXT = "Создать команду"

ROLE_LABELS = {"admin": "лид", "member": "участник"}


def create_team_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=WELCOME_CREATE_TEAM_TEXT, callback_data="create_team")]]
    )


def build_menu_kb(role: str) -> ReplyKeyboardMarkup:
    """Reply keyboard for the person's *active* team. Profile/switch/create
    team are always available regardless of role or how many teams the
    person is in."""
    rows: list[list[str]] = []
    if role == "admin":
        rows.append([BTN_TODAY, BTN_WEEK])
        rows.append([BTN_INVITE, BTN_TIME])
        rows.append([BTN_MEMBERS, BTN_PROFILE])
    else:
        rows.append([BTN_PROFILE])
    rows.append([BTN_SWITCH, BTN_CREATE_TEAM])
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=label) for label in row] for row in rows],
        resize_keyboard=True,
    )


def team_switch_kb(teams: list[tuple[int, str, str]]) -> InlineKeyboardMarkup:
    """teams: list of (team_id, team_name, role)"""
    buttons = []
    for team_id, name, role in teams:
        role_label = ROLE_LABELS[role]
        buttons.append(
            [InlineKeyboardButton(text=f"{name} ({role_label})", callback_data=f"switch:{team_id}")]
        )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def question_kb(field: str, team_id: int, day: str, options: list[tuple[str, int]]) -> InlineKeyboardMarkup:
    row = [
        InlineKeyboardButton(text=label, callback_data=f"q:{team_id}:{field}:{value}:{day}")
        for label, value in options
    ]
    return InlineKeyboardMarkup(inline_keyboard=[row])


def detail_kb(kind: str, team_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=BTN_DETAIL, callback_data=f"detail:{kind}:{team_id}")]]
    )


def profile_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="✏️ Изменить имя", callback_data="edit_name")]]
    )
