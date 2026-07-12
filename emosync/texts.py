MOOD_LABELS = {0: "хорошее 🙂", 1: "нормальное 😐", 2: "тяжело 🙁"}
LOAD_LABELS = {0: "низкая 🟢", 1: "средняя 🟡", 2: "высокая 🔴"}
YES_NO = {1: "да", 0: "нет"}

# One entry per survey question, in the order they are asked.
QUESTIONS = [
    {
        "field": "mood",
        "text": "Как настроение?",
        "options": [(":)", 0), (":|", 1), (":(", 2)],
    },
    {
        "field": "load",
        "text": "Как оценишь свою нагрузку?",
        "options": [("Низкая", 0), ("Средняя", 1), ("Высокая", 2)],
    },
    {
        "field": "blockers",
        "text": "Есть трудности с выполнением задач?",
        "options": [("Есть", 1), ("Нет", 0)],
    },
    {
        "field": "need_help",
        "text": "Нужна помощь коллег или психолога?",
        "options": [("Да", 1), ("Нет", 0)],
    },
]
QUESTION_BY_FIELD = {q["field"]: q for q in QUESTIONS}

START_TEXT = (
    "Привет! Я EmoSync - бот для ежедневных микро-опросов команды.\n\n"
    "Помогаю тимлидам вовремя замечать перегруз и усталость в команде, "
    "пока это ещё можно решить одним разговором."
)

INVALID_INVITE = "Ссылка недействительна, уже использована или истекла. Попроси тимлида создать новую."

ASK_TEAM_NAME = "Введи название новой команды:"

EMPTY_NAME_RETRY = "Имя не может быть пустым. Попробуй ещё раз:"


def admin_team_created(name: str, link: str, survey_time: str) -> str:
    return (
        f"Команда «{name}» создана! 🎉\n\n"
        f"Ссылка для приглашения сотрудников:\n{link}\n\n"
        f"Опрос будет приходить команде по будням в {survey_time}. "
        f"Изменить время можно в меню «⏰ Время опроса»."
    )


def already_member_of_team(team_name: str) -> str:
    return f"Ты уже состоишь в команде «{team_name}». Сделал(а) её активной."


ROLE_LABELS = {"admin": "лид", "member": "участник"}


def hub_text(team_name: str, role: str) -> str:
    return f'Команда: "{team_name}"; Роль: {ROLE_LABELS[role]}'


def switch_confirmed(team_name: str) -> str:
    return f"Активная команда: «{team_name}» ✅"


def member_welcome(team_name: str) -> str:
    return (
        f"Привет! Ты в команде «{team_name}» 🎉\n\n"
        "Раз в будний день бот будет присылать короткий опрос (30 секунд) "
        "о твоём состоянии - настроение, нагрузка, трудности в работе.\n\n"
        "Это не контроль, а забота о команде. Тимлид видит только общую картину "
        "без имён. Твоё имя станет известно тимлиду, только если ты сам попросишь "
        "о помощи или твои ответы покажут, что тебе сейчас особенно тяжело - "
        "чтобы вовремя поддержать, а не оценивать.\n\n"
        "Имя для этой команды подтянулось из твоего профиля Telegram - поменять "
        "его можно в любой момент в «👤 Профиль»."
    )


THANKS_TEXT = "Спасибо! Хорошего дня 🙌"

INVALID_TIME_FORMAT = "Не похоже на время в формате ЧЧ:ММ. Попробуй ещё раз, например 17:00:"


def ask_survey_time_text(team_name: str) -> str:
    return (
        f'Пришли новое время опроса по будням для команды "{team_name}" '
        "в формате ЧЧ:ММ (например, 09:30):"
    )


def survey_time_updated(team_name: str, hhmm: str) -> str:
    return f'Готово! Опрос в команде "{team_name}" теперь будет приходить по будням в {hhmm}.'


def invite_link_text(team_name: str, link: str) -> str:
    return (f'Одноразовая ссылка для приглашения в команду "{team_name}":\n{link}\n\n'
            "Она действует 2 минуты и перестанет работать после первого вступления.")


def team_header(team_name: str, body: str) -> str:
    return f"«{team_name}»\n{body}"


PLATEAU_NOTE = (
    "Три дня подряд ровное «так себе» состояние - похоже на затяжную усталость, "
    "стоит узнать, как дела, даже если по отдельности ответы не выглядят тревожно."
)


def red_alert(team_name: str, name: str, details: str, note: str = "") -> str:
    extra = f"\n\n{note}" if note else ""
    return (
        f"🔴 «{team_name}» - стоит поговорить с {name} в первую очередь\n\n"
        f"{details}{extra}\n\n"
        "Загляни в «📊 Сегодня» за полной картиной по команде."
    )


def stale_survey_alert() -> str:
    return "Этот опрос уже устарел - сегодняшний вопрос придёт отдельным сообщением."
