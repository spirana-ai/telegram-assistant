"""Настройки из файла .env."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
MEDIA_DIR = DATA_DIR / "media"
MEDIA_DIR.mkdir(exist_ok=True)


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, default))


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on", "да")


# Telegram (берутся на https://my.telegram.org → API development tools)
API_ID = _int("TG_API_ID", 0)
API_HASH = os.getenv("TG_API_HASH", "")
SESSION_PATH = str(DATA_DIR / "account")  # файл сессии = доступ к аккаунту, никому не давать

# Claude API (ключ читается SDK из ANTHROPIC_API_KEY)
AI_MODEL = os.getenv("AI_MODEL", "claude-opus-5-5")
AI_EFFORT = os.getenv("AI_EFFORT", "low")  # low / medium / high

TZ = ZoneInfo(os.getenv("TZ_NAME", "Europe/Moscow"))

# Кто вы — помогает ИИ отвечать в вашем стиле
OWNER_ABOUT = os.getenv("OWNER_ABOUT", "")

# Автоответчик
DEBOUNCE_SECONDS = _int("DEBOUNCE_SECONDS", 25)        # ждать, пока собеседник допишет
AWAY_COOLDOWN_HOURS = _int("AWAY_COOLDOWN_HOURS", 6)    # обычный автоответ — не чаще раза в N часов на чат
RULE_COOLDOWN_MINUTES = _int("RULE_COOLDOWN_MINUTES", 60)
MANUAL_PAUSE_MINUTES = _int("MANUAL_PAUSE_MINUTES", 15)  # вы сами писали в чат — автоответ молчит
AI_DAILY_LIMIT_PER_CHAT = _int("AI_DAILY_LIMIT_PER_CHAT", 30)
AI_CONTEXT_MESSAGES = _int("AI_CONTEXT_MESSAGES", 20)

# Удалённые сообщения
ANTIDELETE_MEDIA = _bool("ANTIDELETE_MEDIA", True)
ANTIDELETE_MEDIA_MAX_MB = _int("ANTIDELETE_MEDIA_MAX_MB", 20)
CACHE_DAYS = _int("CACHE_DAYS", 3)
