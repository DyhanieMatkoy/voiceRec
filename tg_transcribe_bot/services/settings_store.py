import json
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

from config.config import (
    DEFAULT_BACKEND,
    DEFAULT_BEAM_SIZE,
    DEFAULT_FALLBACK_MODE,
    DEFAULT_INITIAL_PROMPT,
    DEFAULT_LANGUAGE,
    DEFAULT_MODEL,
    DEFAULT_TEMPERATURE,
    DEFAULT_TRANSLATE,
    SETTINGS_PATH,
)


@dataclass
class TranscriptionSettings:
    backend: str = DEFAULT_BACKEND
    model_name: str = DEFAULT_MODEL
    language: str = DEFAULT_LANGUAGE
    temperature: float = DEFAULT_TEMPERATURE
    beam_size: int = DEFAULT_BEAM_SIZE
    initial_prompt: str = DEFAULT_INITIAL_PROMPT
    translate: bool = DEFAULT_TRANSLATE
    fallback_mode: bool = DEFAULT_FALLBACK_MODE


class SettingsStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._data: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text("{}", encoding="utf-8")
            self._data = {}
            return
        raw = self.path.read_text(encoding="utf-8").strip()
        if not raw:
            self._data = {}
            return
        self._data = json.loads(raw)

    def _save(self) -> None:
        payload = json.dumps(self._data, ensure_ascii=False, indent=2)
        self.path.write_text(payload, encoding="utf-8")

    def get(self, user_id: int) -> TranscriptionSettings:
        key = str(user_id)
        row = self._data.get(key)
        if not row:
            return TranscriptionSettings()
        return TranscriptionSettings(
            backend=row.get("backend", DEFAULT_BACKEND),
            model_name=row.get("model_name", DEFAULT_MODEL),
            language=row.get("language", DEFAULT_LANGUAGE),
            temperature=float(row.get("temperature", DEFAULT_TEMPERATURE)),
            beam_size=int(row.get("beam_size", DEFAULT_BEAM_SIZE)),
            initial_prompt=row.get("initial_prompt", DEFAULT_INITIAL_PROMPT),
            translate=bool(row.get("translate", DEFAULT_TRANSLATE)),
            fallback_mode=bool(row.get("fallback_mode", DEFAULT_FALLBACK_MODE)),
        )

    def set(self, user_id: int, settings: TranscriptionSettings) -> None:
        key = str(user_id)
        with self._lock:
            self._data[key] = asdict(settings)
            self._save()

    def reset(self, user_id: int) -> TranscriptionSettings:
        default_settings = TranscriptionSettings()
        self.set(user_id, default_settings)
        return default_settings


settings_store = SettingsStore(SETTINGS_PATH)
