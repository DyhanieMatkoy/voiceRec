import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"
load_dotenv(ENV_PATH)

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
SETTINGS_PATH = Path(os.getenv("SETTINGS_PATH", BASE_DIR / "user_settings.json"))
TEMP_DIR = Path(os.getenv("TEMP_DIR", BASE_DIR / "temp"))

DEFAULT_MODEL = os.getenv("DEFAULT_MODEL", "large-v3-turbo")
DEFAULT_LANGUAGE = os.getenv("DEFAULT_LANGUAGE", "ru")
DEFAULT_TEMPERATURE = float(os.getenv("DEFAULT_TEMPERATURE", "0.2"))
DEFAULT_BEAM_SIZE = int(os.getenv("DEFAULT_BEAM_SIZE", "5"))
DEFAULT_INITIAL_PROMPT = os.getenv("DEFAULT_INITIAL_PROMPT", "")
DEFAULT_TRANSLATE = os.getenv("DEFAULT_TRANSLATE", "false").lower() == "true"
DEFAULT_FALLBACK_MODE = os.getenv("DEFAULT_FALLBACK_MODE", "false").lower() == "true"

# Бэкенд транскрибации: "whisper" (локальный) или "google" (Google Cloud Speech-to-Text).
DEFAULT_BACKEND = os.getenv("DEFAULT_BACKEND", "whisper")
# Путь к JSON-ключу сервисного аккаунта Google Cloud.
GOOGLE_APPLICATION_CREDENTIALS = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")
# Модель Google Speech-to-Text (latest/chirp/chirp_2/command_and_search/...).
GOOGLE_SPEECH_MODEL = os.getenv("GOOGLE_SPEECH_MODEL", "latest_long")
