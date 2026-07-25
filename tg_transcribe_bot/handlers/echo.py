import asyncio
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable
from uuid import uuid4

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramRetryAfter
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    Message,
    MessageOriginChannel,
    MessageOriginChat,
    MessageOriginHiddenUser,
    MessageOriginUser,
)

from config.config import TEMP_DIR
from handlers.transcription import (
    _extract_audio_source,
    _format_transcription_error,
)
from services.settings_store import settings_store
from services.transcription import transcribe_file

router = Router()


class EchoStates(StatesGroup):
    collecting = State()


# --- Auto-trigger tuning -------------------------------------------------
BURST_WINDOW_SECONDS = 2.0
BURST_THRESHOLD = 2
AUTO_DISABLE_TIMEOUT_SECONDS = 2.0
_RECENT_KEEP_COUNT = 10

# Окно ожидания для отличия одиночного медиа от пачки (сек).
# Пересланные батчем сообщения приходят за 50–200 мс; 0.6 с — с запасом.
MEDIA_BATCH_DELAY = 0.6

# user_id -> список временных меток недавних сообщений (monotonic).
_recent_message_times: dict[int, list[float]] = {}

# user_id -> количество идущих сейчас транскрипций медиа.
# Таймер авто-отключения не срабатывает, пока счётчик > 0.
_inflight_media: dict[int, int] = {}

# user_id -> {"messages": [Message], "task": asyncio.Task}
# Буфер отложенного решения: одиночное медиа vs пачка.
_pending_media_batch: dict[int, dict] = {}


# --- Helpers: author / timestamp / labels --------------------------------
def _user_display_name(user) -> str:
    if user is None:
        return "Unknown"
    parts = [p for p in (user.first_name, user.last_name) if p]
    if parts:
        return " ".join(parts)
    if getattr(user, "username", None):
        return f"@{user.username}"
    return f"User {user.id}"


def _extract_author(message: Message) -> str:
    forward = message.forward_origin
    if forward is not None:
        if isinstance(forward, MessageOriginUser):
            return _user_display_name(forward.sender_user)
        if isinstance(forward, MessageOriginHiddenUser):
            return forward.sender_user_name or "Hidden user"
        if isinstance(forward, MessageOriginChannel):
            chat = forward.chat
            title = getattr(chat, "title", None)
            return title or f"Channel {chat.id}"
        if isinstance(forward, MessageOriginChat):
            chat = forward.sender_chat
            title = getattr(chat, "title", None)
            sig = getattr(forward, "author_signature", None)
            if sig and title:
                return f"{title} ({sig})"
            return title or f"Chat {chat.id}"
    if message.from_user is not None:
        return _user_display_name(message.from_user)
    if message.sender_chat is not None:
        return getattr(message.sender_chat, "title", None) or f"Chat {message.sender_chat.id}"
    return "Unknown"


def _extract_timestamp(message: Message) -> datetime:
    forward = message.forward_origin
    forward_date = getattr(forward, "date", None)
    if forward_date is not None:
        return forward_date
    return message.date or datetime.now(timezone.utc)


def _format_timestamp(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _kind_label(kind: str) -> str:
    return {
        "text": "text",
        "voice": "voice",
        "audio": "audio",
        "video": "video",
        "document": "document",
    }.get(kind, kind)


async def _append_record(state: FSMContext, record: dict) -> int:
    data = await state.get_data()
    messages = data.get("messages", [])
    messages.append(record)
    await state.update_data(messages=messages)
    return len(messages)


def _build_markdown(messages: list[dict]) -> str:
    # Сортируем по оригинальной временной метке сообщения (не по порядку
    # поступления в бот). Формат "YYYY-MM-DD HH:MM:SS" лексикографически
    # сортируем, поэтому достаточно обычной строковой сортировки.
    sorted_messages = sorted(
        messages, key=lambda r: r.get("timestamp") or ""
    )
    created = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    lines: list[str] = [
        "# Echo Session",
        "",
        f"- **Created:** {created}",
        f"- **Messages:** {len(sorted_messages)}",
        "",
        "---",
        "",
    ]
    for index, record in enumerate(sorted_messages, start=1):
        author = record.get("author") or "Unknown"
        ts = record.get("timestamp") or ""
        kind = _kind_label(record.get("kind", "text"))
        content = (record.get("content") or "").strip()
        lines.append(f"## {index}. {author} · {kind}")
        lines.append(f"*{ts}*")
        lines.append("")
        if content:
            lines.append(content)
        else:
            lines.append("_(текст отсутствует)_")
        lines.append("")
        lines.append("---")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# --- MD parsing / re-sorting ---------------------------------------------
_ENTRY_HEADER_RE = re.compile(r"^##\s+\d+\.\s", re.MULTILINE)
_TS_RE = re.compile(r"^\*(.+?)\*\s*$", re.MULTILINE)


def _parse_and_resort_md(text: str) -> str:
    """Парсит готовый Echo Session .md, сортирует записи по timestamp,
    перенумеровывает и пересобирает файл."""
    # Разделяем заголовок (до первого "---") и тело.
    parts = text.split("\n---\n", 1)
    header = parts[0].rstrip("\n")
    body = parts[1] if len(parts) > 1 else ""

    # Разбиваем тело на записи по "\n---\n".
    raw_entries = re.split(r"\n---\n", body.strip())

    entries: list[tuple[str, str]] = []  # (timestamp, entry_text)
    for raw in raw_entries:
        chunk = raw.strip()
        if not chunk or not _ENTRY_HEADER_RE.match(chunk):
            continue
        ts_match = _TS_RE.search(chunk)
        ts = ts_match.group(1).strip() if ts_match else ""
        entries.append((ts, chunk))

    if not entries:
        return text  # не распознали формат — возвращаем как есть

    # Стабильная сортировка по timestamp.
    entries.sort(key=lambda e: e[0])

    # Перенумеровываем заголовки "## N.".
    renumbered: list[str] = []
    for idx, (_, chunk) in enumerate(entries, start=1):
        fixed = re.sub(r"^(##\s+)\d+\.", rf"\g<1>{idx}.", chunk, count=1)
        renumbered.append(fixed)

    now = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    # Обновляем счётчик в заголовке.
    header = re.sub(
        r"(- \*\*Messages:\*\*)\s*\d+", rf"\g<1> {len(entries)}", header
    )
    # Добавляем пометку о сортировке.
    header += f"\n- **Sorted:** {now}"

    return header + "\n\n---\n\n" + "\n\n---\n\n".join(renumbered) + "\n"


# --- Helpers: session finalization + auto-disable timer ------------------
async def _cancel_auto_disable(state: FSMContext) -> None:
    data = await state.get_data()
    task = data.get("disable_task")
    if task is not None and not task.done():
        task.cancel()
    if "disable_task" in data:
        await state.update_data(disable_task=None)


async def _schedule_auto_disable(
    state: FSMContext, bot: Bot, chat_id: int, user_id: int
) -> None:
    data = await state.get_data()
    old_task = data.get("disable_task")
    if old_task is not None and not old_task.done():
        old_task.cancel()
    new_task = asyncio.create_task(
        _auto_disable_after_timeout(state, bot, chat_id, user_id)
    )
    await state.update_data(disable_task=new_task)


async def _auto_disable_after_timeout(
    state: FSMContext, bot: Bot, chat_id: int, user_id: int
) -> None:
    try:
        await asyncio.sleep(AUTO_DISABLE_TIMEOUT_SECONDS)
    except asyncio.CancelledError:
        return

    current = await state.get_state()
    if current != EchoStates.collecting.state:
        return

    data = await state.get_data()
    if not data.get("auto_echo"):
        return  # Ручной режим — никогда не отключаем автоматически.

    # Ждём завершения активных транскрипций — иначе to_thread(transcribe)
    # допишет результат в уже очищенный state и данные потеряются.
    while _inflight_media.get(user_id, 0) > 0:
        try:
            await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            return
        if await state.get_state() != EchoStates.collecting.state:
            return
        if not (await state.get_data()).get("auto_echo"):
            return

    data = await state.get_data()
    messages = data.get("messages", [])
    await state.clear()
    _recent_message_times.pop(user_id, None)
    _pending_media_batch.pop(user_id, None)

    if not messages:
        try:
            await bot.send_message(chat_id, "Echo-сессия завершена: нет собранных сообщений.")
        except Exception:
            pass
        return

    content = _build_markdown(messages)
    filename = f"echo_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    input_file = BufferedInputFile(content.encode("utf-8"), filename=filename)
    try:
        await bot.send_document(
            chat_id,
            input_file,
            caption=f"Echo-файл (авто): {len(messages)} сообщ.",
        )
    except Exception:
        pass


async def _finalize_echo_session(
    message: Message, state: FSMContext, *, caption_prefix: str = "Echo-файл"
) -> None:
    await _cancel_auto_disable(state)
    data = await state.get_data()
    messages = data.get("messages", [])
    user_id = message.from_user.id if message.from_user else None
    await state.clear()
    if user_id is not None:
        _recent_message_times.pop(user_id, None)
        _pending_media_batch.pop(user_id, None)
    if not messages:
        await message.answer("Нет собранных сообщений. Сессия завершена без файла.")
        return
    content = _build_markdown(messages)
    filename = f"echo_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    input_file = BufferedInputFile(content.encode("utf-8"), filename=filename)
    await message.answer_document(
        input_file,
        caption=f"{caption_prefix}: {len(messages)} сообщ.",
    )


# --- Helpers: message collection (shared by handlers + middleware) -------
async def _safe_reply(message: Message, text: str) -> None:
    """Reply, honoring Telegram's 429 Retry-After if rate-limited."""
    try:
        await message.reply(text)
    except TelegramRetryAfter as exc:
        await asyncio.sleep(exc.retry_after or 1)
        try:
            await message.reply(text)
        except Exception:
            pass


async def _collect_text_record(message: Message, state: FSMContext) -> None:
    record = {
        "author": _extract_author(message),
        "timestamp": _format_timestamp(_extract_timestamp(message)),
        "kind": "text",
        "content": message.text or "",
    }
    total = await _append_record(state, record)
    await _safe_reply(message, f"✓ #{total}")


async def _collect_media_message(message: Message, state: FSMContext) -> None:
    file_id, media_type, extension = _extract_audio_source(message)
    if not file_id:
        await message.reply(
            "Поддерживаются только текст, voice, audio, video и медиа-документы."
        )
        return

    settings = settings_store.get(message.from_user.id)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = TEMP_DIR / f"echo_{message.from_user.id}_{uuid4().hex}{extension}"
    status = await message.reply("Скачиваю и транскрибирую...")

    _uid = message.from_user.id
    _inflight_media[_uid] = _inflight_media.get(_uid, 0) + 1
    try:
        file = await message.bot.get_file(file_id)
        await message.bot.download_file(file.file_path, destination=temp_path)
        text = await asyncio.to_thread(transcribe_file, Path(temp_path), settings, None)

        record = {
            "author": _extract_author(message),
            "timestamp": _format_timestamp(_extract_timestamp(message)),
            "kind": media_type,
            "content": (text or "").strip(),
        }
        total = await _append_record(state, record)
        label = _kind_label(media_type)
        suffix = "" if text else " (текст не распознан)"
        await status.edit_text(f"✓ #{total} · {label}{suffix}")
    except Exception as exc:
        await status.edit_text(_format_transcription_error(exc))
        return
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        # Декремент ПОСЛЕ добавления записи — иначе таймер авто-отключения
        # увидит inflight=0 до записи и соберёт MD без последнего сообщения.
        _inflight_media[_uid] = max(0, _inflight_media.get(_uid, 1) - 1)


# --- Commands ------------------------------------------------------------
@router.message(Command("echo"))
async def cmd_echo(message: Message, state: FSMContext) -> None:
    current = await state.get_state()
    if current == EchoStates.collecting.state:
        data = await state.get_data()
        if data.get("auto_echo"):
            # Перевод из авто-режима в ручной: отключаем таймер авто-завершения.
            await _cancel_auto_disable(state)
            await state.update_data(auto_echo=False)
            await message.answer(
                "✅ Echo переведён в ручной режим.\n"
                "Авто-отключение выключено. /done — завершить, /cancel — отмена."
            )
            return
        count = len(data.get("messages", []))
        await message.answer(
            f"Echo-режим уже активен (ручной). Собрано: {count}.\n"
            "/done — завершить, /cancel — отмена."
        )
        return
    await state.set_state(EchoStates.collecting)
    await state.update_data(messages=[], auto_echo=False, disable_task=None)
    await message.answer(
        "Echo-режим запущен (ручной).\n"
        "Отправляйте текстовые, голосовые и аудио сообщения — я соберу их "
        "в один markdown-файл с указанием автора и времени.\n\n"
        "/done — завершить и получить .md файл\n"
        "/cancel — отменить сбор"
    )


@router.message(StateFilter(EchoStates.collecting), Command("done"))
async def cmd_done(message: Message, state: FSMContext) -> None:
    await _finalize_echo_session(message, state)


@router.message(StateFilter(EchoStates.collecting), Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    await _cancel_auto_disable(state)
    user_id = message.from_user.id if message.from_user else None
    await state.clear()
    if user_id is not None:
        _recent_message_times.pop(user_id, None)
        _pending_media_batch.pop(user_id, None)
    await message.answer("Echo-режим отменён. Собранные данные очищены.")


# --- Sort existing .md file ----------------------------------------------
@router.message(Command("sort"))
async def cmd_sort(message: Message) -> None:
    """Сортирует готовый Echo .md файл по хронологии оригинальных сообщений.

    Использование:
      1. Ответить /sort на сообщение с .md файлом.
      2. Прикрепить .md файл с подписью /sort.
    """
    doc_message = None

    # Вариант 1: ответ на сообщение с документом.
    if message.reply_to_message and message.reply_to_message.document:
        doc_message = message.reply_to_message

    # Вариант 2: .md в этом же сообщении (caption == "/sort").
    elif message.document and (message.caption or "").strip().startswith("/sort"):
        doc_message = message

    if doc_message is None:
        await message.answer(
            "Пришлите .md файл с подписью /sort\n"
            "или ответьте /sort на сообщение с .md файлом."
        )
        return

    doc = doc_message.document
    file_name = (doc.file_name or "").lower()
    if not file_name.endswith(".md"):
        await message.answer("Поддерживаются только .md файлы, созданные этим ботом.")
        return

    status = await message.answer("Сортирую…")
    try:
        file = await message.bot.get_file(doc.file_id)
        bio = await message.bot.download_file(file.file_path)
        text = bio.read().decode("utf-8")
        sorted_text = _parse_and_resort_md(text)
    except Exception as exc:
        await status.edit_text(f"Ошибка: {exc}")
        return

    out_name = (doc.file_name or "echo.md").rsplit(".", 1)[0] + "_sorted.md"
    output = BufferedInputFile(sorted_text.encode("utf-8"), filename=out_name)
    await status.edit_text("Готово:")
    await message.answer_document(output, caption=f"Отсортировано: {out_name}")


# --- Collectors (echo state active) --------------------------------------
@router.message(
    StateFilter(EchoStates.collecting),
    F.text & ~F.text.startswith("/"),
)
async def collect_text(message: Message, state: FSMContext) -> None:
    await _collect_text_record(message, state)


@router.message(
    StateFilter(EchoStates.collecting),
    F.audio | F.voice | F.video | F.document,
)
async def collect_media(message: Message, state: FSMContext) -> None:
    await _collect_media_message(message, state)


# --- Media batch resolver ------------------------------------------------
async def _resolve_media_batch(
    user_id: int, state: FSMContext, bot: Bot, chat_id: int
) -> None:
    """Через MEDIA_BATCH_DELAY решает: 1 сообщение → транскрипция, ≥2 → echo."""
    try:
        await asyncio.sleep(MEDIA_BATCH_DELAY)
    except asyncio.CancelledError:
        return

    batch = _pending_media_batch.pop(user_id, None)
    if batch is None:
        return

    messages: list[Message] = batch["messages"]

    if len(messages) >= 2:
        # ПАЧКА → echo-режим, собираем все сообщения.
        await state.set_state(EchoStates.collecting)
        await state.update_data(messages=[], auto_echo=True, disable_task=None)
        try:
            await bot.send_message(
                chat_id,
                f"⚡ <b>Echo включён автоматически</b>\n"
                f"Обнаружено {len(messages)} сообщений — собираю в .md файл.\n"
                f"Через {AUTO_DISABLE_TIMEOUT_SECONDS:.0f} с бездействия файл придёт сюда.\n"
                "/echo — ручной режим · /done — сейчас · /cancel — отмена",
            )
        except Exception:
            pass

        for msg in messages:
            if msg.voice or msg.audio or msg.video or msg.document:
                await _collect_media_message(msg, state)
            elif msg.text:
                await _collect_text_record(msg, state)

        await _schedule_auto_disable(state, bot, chat_id, user_id)
    else:
        # ОДИНОЧНОЕ → обычная индивидуальная транскрипция.
        from handlers.transcription import transcribe_forwarded_audio
        await transcribe_forwarded_audio(messages[0])


# --- Auto-trigger middleware ---------------------------------------------
async def echo_auto_trigger_middleware(
    handler: Callable[[Message, dict[str, Any]], Awaitable[Any]],
    event: Message,
    data: dict[str, Any],
) -> Any:
    """Dispatcher-level outer middleware.

    Для медиа (voice/audio/video/document) использует отложенное решение:
    буферизует сообщения MEDIA_BATCH_DELAY секунд, затем:
      - 1 сообщение  → индивидуальная транскрипция;
      - ≥2 сообщений → echo-режим, ВСЕ сообщения собираются в .md.

    Для текста сохранена старая burst-логика (BURST_THRESHOLD за BURST_WINDOW).
    """
    user = event.from_user
    if user is None:
        return await handler(event, data)

    # Команды идут своим чередом.
    text = event.text or ""
    if text.startswith("/"):
        return await handler(event, data)

    state: FSMContext | None = data.get("state")
    if state is None:
        return await handler(event, data)

    user_id = user.id
    chat_id = event.chat.id
    is_media = bool(event.voice or event.audio or event.video or event.document)

    # --- Echo уже активен: собираем + сбрасываем таймер ---
    current_state = await state.get_state()
    if current_state == EchoStates.collecting.state:
        session = await state.get_data()
        if session.get("auto_echo"):
            await _schedule_auto_disable(state, event.bot, chat_id, user_id)
        return await handler(event, data)

    # --- Echo не активен ---

    # Если уже идёт буферизация медиа-пачки — добавляем сообщение в неё.
    batch = _pending_media_batch.get(user_id)
    if batch is not None:
        batch["messages"].append(event)
        # Медиа продлевает окно ожидания; текст — нет (текст не запускает пачку).
        if is_media:
            old_task = batch.get("task")
            if old_task is not None and not old_task.done():
                old_task.cancel()
            batch["task"] = asyncio.create_task(
                _resolve_media_batch(user_id, state, event.bot, chat_id)
            )
        return None  # Не передаём в хендлер — решение отложено.

    # Нет pending-пачки. Медиа → запускаем новую буферизацию.
    if is_media:
        _pending_media_batch[user_id] = {
            "messages": [event],
            "task": asyncio.create_task(
                _resolve_media_batch(user_id, state, event.bot, chat_id)
            ),
        }
        return None

    # Текст без pending-пачки: burst-логика для текста.
    now = time.monotonic()
    recent = _recent_message_times.setdefault(user_id, [])
    recent.append(now)
    del recent[:-_RECENT_KEEP_COUNT]
    recent[:] = [t for t in recent if now - t <= BURST_WINDOW_SECONDS]

    if len(recent) >= BURST_THRESHOLD:
        await state.set_state(EchoStates.collecting)
        await state.update_data(messages=[], auto_echo=True, disable_task=None)
        try:
            await event.answer(
                "⚡ <b>Echo включён автоматически</b>\n"
                "Обнаружена серия сообщений — собираю в .md файл.\n"
                f"Через {AUTO_DISABLE_TIMEOUT_SECONDS:.0f} с бездействия файл придёт сюда.\n"
                "/echo — ручной режим · /done — сейчас · /cancel — отмена"
            )
        except Exception:
            pass
        await _collect_text_record(event, state)
        await _schedule_auto_disable(state, event.bot, chat_id, user_id)
        return None

    return await handler(event, data)
