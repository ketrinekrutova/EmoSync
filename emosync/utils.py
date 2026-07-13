from datetime import date, datetime, timedelta

from emosync import config


def now() -> datetime:
    return datetime.now(config.TIMEZONE)


def today_str() -> str:
    return now().date().isoformat()


def week_bounds() -> tuple[str, str]:
    d = now().date()
    start = d - timedelta(days=d.weekday())
    end = start + timedelta(days=6)
    return start.isoformat(), end.isoformat()


def month_prefix() -> str:
    return now().strftime("%Y-%m")


def last_n_days(day: str, n: int) -> list[str]:
    """n calendar days ending at and including `day`, oldest first. Surveys
    fire every day (including weekends), so streak logic is plain calendar
    days rather than business days."""
    d = date.fromisoformat(day)
    return [(d - timedelta(days=i)).isoformat() for i in range(n - 1, -1, -1)]


def ru_date(iso_day: str) -> str:
    d = date.fromisoformat(iso_day)
    return d.strftime("%d.%m.%Y")


def ru_month(iso_prefix: str) -> str:
    d = date.fromisoformat(f"{iso_prefix}-01")
    return d.strftime("%m.%Y")


def ru_plural(n: int, one: str, few: str, many: str) -> str:
    n_abs = abs(n)
    if n_abs % 10 == 1 and n_abs % 100 != 11:
        return one
    if 2 <= n_abs % 10 <= 4 and not 12 <= n_abs % 100 <= 14:
        return few
    return many
