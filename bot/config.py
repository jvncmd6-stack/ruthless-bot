import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


def _get_str(key: str) -> str:
    val = os.getenv(key, "").strip()
    if not val:
        raise RuntimeError(f"[FATAL] Environment variable '{key}' belum diset di Railway!")
    return val


def _get_int(key: str) -> int:
    raw = _get_str(key)
    try:
        return int(raw)
    except ValueError as err:
        raise RuntimeError(f"[FATAL] Environment variable '{key}' harus berupa angka bulat.") from err


def _get_int_list(key: str) -> tuple[int, ...]:
    raw = _get_str(key)
    try:
        items = tuple(int(x.strip()) for x in raw.split(",") if x.strip())
    except ValueError as err:
        raise RuntimeError(f"[FATAL] '{key}' harus berupa daftar ID angka dipisah koma.") from err
    if not items:
        raise RuntimeError(f"[FATAL] '{key}' tidak boleh kosong.")
    return items


@dataclass(frozen=True)
class Settings:
    bot_token: str
    database_url: str
    owner_id: int
    main_group_id: int
    log_group_id: int
    allowed_group_ids: tuple[int, ...]
    circle_name: str
    member_id_prefix: str
    timezone: str
    max_warnings: int
    default_mute_minutes: int
    anti_flood_limit: int
    anti_flood_window_sec: int


def load_settings() -> Settings:
    return Settings(
        bot_token=_get_str("BOT_TOKEN"),
        database_url=_get_str("DATABASE_URL"),
        owner_id=_get_int("OWNER_ID"),
        main_group_id=_get_int("MAIN_GROUP_ID"),
        log_group_id=_get_int("LOG_GROUP_ID"),
        allowed_group_ids=_get_int_list("ALLOWED_GROUP_IDS"),
        circle_name=_get_str("CIRCLE_NAME"),
        member_id_prefix=_get_str("MEMBER_ID_PREFIX"),
        timezone=_get_str("TIMEZONE"),
        max_warnings=_get_int("MAX_WARNINGS"),
        default_mute_minutes=_get_int("DEFAULT_MUTE_MINUTES"),
        anti_flood_limit=_get_int("ANTI_FLOOD_LIMIT"),
        anti_flood_window_sec=_get_int("ANTI_FLOOD_WINDOW_SEC"),
    )


settings = load_settings()
